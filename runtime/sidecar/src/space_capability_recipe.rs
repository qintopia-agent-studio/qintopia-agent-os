//! Closed bindings for Space text jobs. Metadata selects code, never a destination.
use anyhow::{bail, Context, Result};
use serde_json::{Map, Value};

pub(crate) const RECIPE_METADATA_KEY: &str = "space_execution_recipe";
pub(crate) const QIWE_TEXT_TEMPLATE_V1: &str = "qiwe_text_template_v1";

type PrepareText = fn(&Map<String, Value>, bool) -> Result<Box<dyn TextContent>>;
#[cfg(any(
    test,
    feature = "qiwe-staging-adapter",
    feature = "qiwe-production-adapter"
))]
type Rendered<'a> = futures::future::BoxFuture<'a, Result<Option<String>, &'static str>>;

#[derive(Debug, Clone, Copy)]
pub(crate) struct RegisteredRecipe {
    pub(crate) key: &'static str,
    pub(crate) prepare: PrepareText,
}

// A prepared job owns its validated input. No channel credentials or send handle.
pub(crate) trait TextContent: std::fmt::Debug + Send + Sync {
    #[cfg(any(
        test,
        feature = "qiwe-staging-adapter",
        feature = "qiwe-production-adapter"
    ))]
    fn render<'a>(&'a self, work_item: uuid::Uuid, names: &'a [String]) -> Rendered<'a>;
}

pub(crate) const TEMPLATE: RegisteredRecipe = RegisteredRecipe {
    key: QIWE_TEXT_TEMPLATE_V1,
    prepare: Template::prepare,
};

const RECIPES: &[RegisteredRecipe] = &[
    TEMPLATE,
    #[cfg(test)]
    RegisteredRecipe {
        key: "demo_count",
        prepare: tests::Count::prepare,
    },
];

impl RegisteredRecipe {
    pub(crate) fn validate_approval(self, policy: &str) -> Result<()> {
        if policy != "space_admin_confirmation" {
            bail!("{} requires space_admin_confirmation", self.key);
        }
        Ok(())
    }
}

pub(crate) fn from_capability_metadata(metadata: &Value) -> Result<RegisteredRecipe> {
    let key = metadata
        .get(RECIPE_METADATA_KEY)
        .and_then(Value::as_str)
        .context("deterministic capability has no registered execution recipe")?;
    RECIPES
        .iter()
        .find(|r| r.key == key)
        .copied()
        .context("deterministic capability execution recipe is not registered")
}

pub(crate) fn is_registered_metadata(metadata: &Value) -> bool {
    from_capability_metadata(metadata).is_ok()
}

const SUBJECT_NAMES_PLACEHOLDER: &str = "{{subject_names}}";
const MAX_TEMPLATE_CHARS: usize = 4000;

#[derive(Debug)]
struct Template {
    text: String,
    separator: String,
}

impl Template {
    fn prepare(input: &Map<String, Value>, has_subjects: bool) -> Result<Box<dyn TextContent>> {
        let template = Self {
            text: input
                .get("text_template")
                .and_then(Value::as_str)
                .context("text_template is required")?
                .trim()
                .to_owned(),
            separator: input
                .get("subject_name_separator")
                .and_then(Value::as_str)
                .unwrap_or("、")
                .to_owned(),
        };
        validate_text_template(&template.text)?;
        if template.separator.chars().count() > 16
            || template.separator.chars().any(char::is_control)
        {
            bail!("subject_name_separator is invalid");
        }
        if template.text.contains(SUBJECT_NAMES_PLACEHOLDER) && !has_subjects {
            bail!("subject_names placeholder requires canonical event subject_user_ids");
        }
        Ok(Box::new(template))
    }
}

impl TextContent for Template {
    #[cfg(any(
        test,
        feature = "qiwe-staging-adapter",
        feature = "qiwe-production-adapter"
    ))]
    fn render<'a>(&'a self, _: uuid::Uuid, names: &'a [String]) -> Rendered<'a> {
        Box::pin(async move {
            let rendered = self
                .text
                .replace(SUBJECT_NAMES_PLACEHOLDER, &names.join(&self.separator));
            if rendered.trim().is_empty()
                || rendered.chars().count() > MAX_TEMPLATE_CHARS
                || rendered.chars().any(char::is_control)
            {
                return Err("text_template_render_failed");
            }
            Ok(Some(rendered))
        })
    }
}

fn validate_text_template(template: &str) -> Result<()> {
    let trimmed = template.trim();
    if trimmed.is_empty() || trimmed.chars().count() > MAX_TEMPLATE_CHARS {
        bail!("text_template must contain between 1 and {MAX_TEMPLATE_CHARS} characters");
    }
    if trimmed.chars().any(char::is_control) {
        bail!("text_template contains control characters");
    }
    let without_subjects = trimmed.replace(SUBJECT_NAMES_PLACEHOLDER, "");
    if without_subjects.contains("{{") || without_subjects.contains("}}") {
        bail!("text_template contains an unsupported placeholder");
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[derive(Debug)]
    pub(super) struct Count(u64);
    impl Count {
        pub(super) fn prepare(input: &Map<String, Value>, _: bool) -> Result<Box<dyn TextContent>> {
            Ok(Box::new(Self(
                input
                    .get("count")
                    .and_then(Value::as_u64)
                    .context("count is required")?,
            )))
        }
    }
    impl TextContent for Count {
        fn render<'a>(&'a self, work_item: uuid::Uuid, _: &'a [String]) -> Rendered<'a> {
            Box::pin(async move {
                tokio::task::yield_now().await;
                if work_item.is_nil() || self.0 > 100 {
                    return Err("demo_count_unavailable");
                }
                Ok((self.0 > 0).then(|| format!("待办 {} 项", self.0)))
            })
        }
    }

    #[tokio::test]
    async fn count_is_independent_of_templates_and_cannot_relax_approval() {
        let count = from_capability_metadata(&json!({RECIPE_METADATA_KEY:"demo_count"})).unwrap();
        assert!(count.validate_approval("none").is_err());
        let input = json!({"text_template":"not a count"});
        assert!((count.prepare)(input.as_object().unwrap(), false).is_err());
        let input = json!({"count":2});
        assert!((TEMPLATE.prepare)(input.as_object().unwrap(), false).is_err());
        let content = (count.prepare)(input.as_object().unwrap(), false).unwrap();
        assert_eq!(
            content
                .render(uuid::Uuid::new_v4(), &[])
                .await
                .unwrap()
                .as_deref(),
            Some("待办 2 项")
        );
    }

    #[test]
    fn recipe_dispatch_is_metadata_driven_and_closed() {
        let metadata = json!({RECIPE_METADATA_KEY: QIWE_TEXT_TEMPLATE_V1});
        assert_eq!(
            from_capability_metadata(&metadata)
                .expect("registered recipe")
                .key,
            QIWE_TEXT_TEMPLATE_V1
        );
        assert!(!is_registered_metadata(&json!({})));
        assert!(!is_registered_metadata(
            &json!({RECIPE_METADATA_KEY: "arbitrary_http"})
        ));
    }
}
