#![recursion_limit = "256"]

mod activity_lifecycle;
mod automation_dispatcher;
#[allow(dead_code)]
mod bounded_http;
mod channel_event_mapping;
mod collaboration;
mod config;
mod consumer;
mod context_mcp_server;
mod context_tools;
mod conversation_ingress;
mod conversation_policy;

mod daily_case_report;
mod daily_case_report_analyze;
mod daily_case_report_cutover;
mod daily_case_report_mcp;
mod daily_case_report_narrative;
mod daily_case_report_render;
mod daily_digest_publisher;
#[cfg(test)]
mod daily_news;
mod db;
mod embedding_worker;
mod erhua_morning_brief_news;
mod event;
mod event_signal;
mod evidence;
#[cfg(all(test, feature = "postgres-integration-tests"))]
mod foundation_test_support;
mod graph_projection;
mod group_message_send;
mod health;
#[cfg_attr(
    any(
        not(any(test, feature = "huabaosi-feishu-mirror-adapter")),
        all(
            feature = "xiaoman-feishu-poster-adapter",
            not(any(
                feature = "huabaosi-production-adapter",
                feature = "huabaosi-staging-adapter",
                feature = "qiwe-production-adapter",
                feature = "qiwe-staging-adapter"
            ))
        )
    ),
    allow(dead_code, unused_imports, unused_variables)
)]
mod huabaosi_feishu_artifact_mirror;
mod huabaosi_wecom_canary;
mod huabaosi_wecom_policy;
mod huabaosi_wecom_shadow;
mod identity_alias;
mod identity_backfill;
mod identity_bootstrap;
#[cfg_attr(
    not(any(
        feature = "huabaosi-production-adapter",
        feature = "huabaosi-staging-adapter"
    )),
    allow(dead_code)
)]
mod image_generation;
mod knowledge;
mod local_http;
mod mcp_server;
mod media_identity;
mod media_upload;
mod member_profile;
mod message_search;
mod nats_connection;
mod operations;
mod operations_intake;
pub mod person_collaboration;
#[cfg(all(test, target_os = "linux", feature = "postgres-integration-tests"))]
#[path = "../../../skills/person-foundation/tests/linux_production_probe.rs"]
mod person_foundation_linux_validation;
#[cfg(all(test, feature = "postgres-integration-tests"))]
#[path = "../../../skills/pms-operations/tests/broker_driver.rs"]
mod pms_local_journey_tests;
#[cfg_attr(not(feature = "xiaoman-feishu-poster-adapter"), allow(dead_code))]
mod poster_delivery;
#[cfg_attr(
    not(feature = "xiaoman-feishu-poster-adapter"),
    allow(dead_code, unused_imports)
)]
mod poster_notification;
pub mod qiwe_claimable_image_sources;
mod qiwe_image_send;
pub mod qiwe_image_send_state;
#[cfg(any(
    test,
    feature = "qiwe-staging-adapter",
    feature = "qiwe-production-adapter"
))]
mod qiwe_text_protocol;
mod qiwe_text_send;
mod raw_archive;
#[cfg(test)]
mod registry_build_support;
pub mod resident_welcome;
mod smoke;
mod space_agent_turn;
mod space_agent_turn_broker;
mod space_automation_execution;
mod space_capability_recipe;
mod space_configuration;
#[cfg(test)]
mod space_configuration_integration_tests;
mod space_programming_extension;
mod space_turn_policy;
mod strict_json;
mod url_policy;
mod workbench;
mod xiaoman_activity;
mod xiaoman_real_activity_evidence;

use anyhow::Result;
use clap::Parser;
use config::{Cli, Command};
use std::future::Future;

async fn run_with_optional_task<C, B, F>(
    enabled: bool,
    consumer: C,
    task: F,
    exited_code: &'static str,
    unavailable_code: &'static str,
) -> Result<()>
where
    C: Future<Output = Result<()>>,
    B: Future<Output = Result<()>> + Send + 'static,
    F: FnOnce() -> B + Send + 'static,
{
    let task = enabled.then(|| {
        tokio::spawn(async move {
            match task().await {
                Ok(()) => tracing::error!(code = exited_code, "optional service stopped"),
                Err(error) => tracing::error!(
                    code = unavailable_code,
                    reason = %person_collaboration::foundation_error_code(&error),
                    "optional service unavailable"
                ),
            }
        })
    });
    let result = consumer.await;
    if let Some(task) = task {
        task.abort();
    }
    result
}

#[tokio::main]
async fn main() -> Result<()> {
    dotenvy::dotenv().ok();
    tracing_subscriber::fmt()
        .with_env_filter(tracing_subscriber::EnvFilter::from_default_env())
        .init();

    let cli = Cli::parse();
    let command = cli.command.clone();
    match command {
        #[cfg(feature = "welcome-synthetic-driver")]
        Command::WelcomeSynthetic { step } => resident_welcome::local_driver::run(step).await,
        Command::RunCollaborationLocal { port, init_fixture } => {
            person_collaboration::local_server::run(port, init_fixture).await
        }
        Command::RunCollaborationProductionUi { port } => {
            person_collaboration::run_production_ui(port).await
        }
        Command::RunFoundationProduction => person_collaboration::run_production_broker().await,
        Command::ConfigureFoundationProduction { apply, status } => {
            person_collaboration::run_production_configuration(apply, status)
                .await
                .map_err(|error| {
                    anyhow::anyhow!(person_collaboration::foundation_error_code(&error))
                })
        }
        Command::BootstrapCollaborationAccount { person, username } => {
            person_collaboration::auth_server::bootstrap(person, &username).await
        }
        Command::BootstrapCollaborationProductionAccount { person, username } => {
            person_collaboration::bootstrap_production_account(person, &username).await
        }
        Command::SharedWelcomeCardLedger => resident_welcome::shared::run().await,
        Command::ResidentArrivalIngress { port } => {
            resident_welcome::arrival::run_ingress(port).await
        }
        Command::ResidentArrivalLedger => resident_welcome::arrival::run().await,
        Command::RunWelcomeLocal { port } => resident_welcome::local_server::run(port).await,
        Command::Check => health::check(&cli).await,
        Command::Migrate => migrate(&cli).await,
        Command::Run => {
            let broker_enabled =
                std::env::var("QINTOPIA_FOUNDATION_PRODUCTION_ENABLE").as_deref() == Ok("1");
            let events_enabled =
                std::env::var("QINTOPIA_PMS_EVENTS_PRODUCTION_ENABLE").as_deref() == Ok("1");
            run_with_optional_task(
                broker_enabled,
                run_with_optional_task(
                    events_enabled,
                    consumer::run(cli),
                    || async {
                        let port =
                            std::env::var("QINTOPIA_PMS_EVENTS_PRODUCTION_PORT")?.parse::<u16>()?;
                        person_collaboration::run_production_payment_events(port).await
                    },
                    "pms_payment_listener_exited",
                    "pms_payment_listener_unavailable",
                ),
                person_collaboration::run_production_broker,
                "foundation_broker_exited",
                "foundation_broker_unavailable",
            )
            .await
        }
        Command::RunEmbeddingWorker { check_only } => embedding_worker::run(cli, check_only).await,
        Command::RunIdentityWorker {
            check_only,
            batch_size,
            poll_seconds,
            chat_id,
            member_map_ttl_seconds,
        } => {
            identity_backfill::run_worker(
                &cli,
                identity_backfill::IdentityWorkerOptions {
                    check_only,
                    batch_size,
                    poll_seconds,
                    chat_id,
                    member_map_ttl_seconds,
                },
            )
            .await
        }
        Command::RunMemberProfileWorker {
            check_only,
            quiet,
            batch_size,
            poll_seconds,
            chat_id,
        } => {
            member_profile::run_profile_worker(
                &cli,
                member_profile::ProfileWorkerOptions {
                    check_only,
                    quiet,
                    batch_size,
                    poll_seconds,
                    chat_id,
                },
            )
            .await
        }
        Command::RunGraphProjectionWorker {
            check_only,
            batch_size,
            poll_seconds,
            chat_id,
        } => {
            graph_projection::run_worker(
                &cli,
                graph_projection::GraphProjectionWorkerOptions {
                    check_only,
                    batch_size,
                    poll_seconds,
                    chat_id,
                },
            )
            .await
        }
        Command::RunEventSignalWorker {
            check_only,
            once,
            chat_id,
            date,
            poll_seconds,
            limit,
        } => {
            event_signal::run_worker(
                &cli,
                event_signal::EventSignalWorkerOptions {
                    check_only,
                    once,
                    chat_id,
                    date,
                    poll_seconds,
                    limit,
                },
            )
            .await
        }
        Command::RunRawArchiveWorker {
            check_only,
            batch_size,
            poll_seconds,
            chat_id,
        } => {
            raw_archive::run_worker(
                &cli,
                raw_archive::ArchiveWorkerOptions {
                    check_only,
                    batch_size,
                    poll_seconds,
                    chat_id,
                },
            )
            .await
        }
        Command::RunAutomationDispatcher {
            once,
            apply,
            dry_run,
            batch_size,
            poll_seconds,
        } => {
            automation_dispatcher::run(
                &cli,
                automation_dispatcher::DispatcherOptions {
                    once,
                    apply,
                    dry_run,
                    batch_size,
                    poll_seconds,
                },
            )
            .await
        }
        Command::RunSpaceAutomationExecutionWorker {
            once,
            apply,
            dry_run,
            work_item_id,
            poll_seconds,
        } => {
            space_automation_execution::run(
                &cli,
                space_automation_execution::ExecutionWorkerOptions {
                    once,
                    apply,
                    dry_run,
                    work_item_id,
                    poll_seconds,
                },
            )
            .await
        }
        Command::RunSpaceAgentTurnBroker { socket_path } => {
            space_agent_turn_broker::run(&cli, socket_path).await
        }
        Command::Smoke {
            timeout_seconds,
            poll_interval_ms,
        } => smoke::run(&cli, timeout_seconds, poll_interval_ms).await,
        Command::InspectMessage {
            platform,
            message_id,
        } => smoke::inspect_message(&cli, &platform, &message_id).await,
        Command::McpMessageStore => mcp_server::run(&cli).await,
        Command::McpContext => context_mcp_server::run(&cli).await,
        Command::ImportKnowledgeSnapshot {
            public_jsonl,
            internal_jsonl,
            member_scoped_jsonl,
            source_key,
            source_title,
        } => {
            knowledge::run_import_snapshot(
                &cli,
                public_jsonl,
                internal_jsonl,
                member_scoped_jsonl,
                source_key,
                source_title,
            )
            .await
        }
        Command::SearchMessageStore {
            query,
            search_mode,
            chat_id,
            sender_id,
            chat_type,
            message_kind,
            since,
            until,
            limit,
            caller,
            purpose,
        } => {
            let request = message_search::SearchRequest {
                query: query.unwrap_or_default(),
                search_mode,
                chat_id: chat_id.unwrap_or_default(),
                sender_id: sender_id.unwrap_or_default(),
                chat_type: chat_type.unwrap_or_default(),
                message_kind: message_kind.unwrap_or_default(),
                since,
                until,
                limit,
                caller,
                purpose,
            };
            message_search::run_cli(&cli, request).await
        }
        Command::IdentityBackfill {
            apply,
            dry_run,
            refresh,
            limit,
            chat_id,
            sender_id,
            request_delay_ms,
            sync_room_members,
        } => {
            identity_backfill::run(
                &cli,
                identity_backfill::BackfillOptions {
                    apply,
                    dry_run,
                    refresh,
                    limit,
                    chat_id,
                    sender_id,
                    request_delay_ms,
                    sync_room_members,
                },
            )
            .await
        }
        Command::IdentityBootstrapPersons {
            apply,
            dry_run,
            chat_id,
            limit,
        } => {
            identity_bootstrap::run(
                &cli,
                identity_bootstrap::BootstrapOptions {
                    apply,
                    dry_run,
                    chat_id,
                    limit,
                },
            )
            .await
        }
        Command::ErhuaMemberSafeAlias {
            apply,
            dry_run,
            payload_json,
            payload_file,
            approval,
        } => {
            identity_alias::run(
                &cli,
                identity_alias::SafeAliasOptions {
                    apply,
                    dry_run,
                    payload_json,
                    payload_file,
                    approval,
                },
            )
            .await
        }
        Command::ErhuaMemberSafeIdentity {
            apply,
            dry_run,
            payload_json,
            payload_file,
            approval,
        } => {
            identity_alias::run_safe_identity(
                &cli,
                identity_alias::SafeIdentityOptions {
                    apply,
                    dry_run,
                    payload_json,
                    payload_file,
                    approval,
                },
            )
            .await
        }
        Command::ErhuaMemberSpeakerCanarySenderMap { chat_id } => {
            identity_bootstrap::run_speaker_canary_sender_map(&cli, chat_id).await
        }
        Command::MemberProfile {
            apply,
            dry_run,
            quiet,
            chat_id,
            limit,
        } => {
            member_profile::run_profile(
                &cli,
                member_profile::ProfileOptions {
                    apply,
                    dry_run,
                    quiet,
                    chat_id,
                    limit,
                },
            )
            .await
        }
        Command::DailyDigest {
            apply,
            dry_run,
            quiet,
            chat_id,
            date,
        } => {
            member_profile::run_digest(
                &cli,
                member_profile::DigestOptions {
                    apply,
                    dry_run,
                    quiet,
                    chat_id,
                    date,
                },
            )
            .await
        }
        Command::EventSignal {
            apply,
            dry_run,
            chat_id,
            date,
            limit,
        } => {
            event_signal::run(
                &cli,
                event_signal::EventSignalOptions {
                    apply,
                    dry_run,
                    chat_id,
                    date,
                    limit,
                },
            )
            .await
        }
        Command::AgentosDailyDigestWorker {
            dry_run,
            once,
            quiet,
            chat_id,
            date,
            poll_seconds,
        } => {
            member_profile::run_digest_worker(
                &cli,
                member_profile::DigestWorkerOptions {
                    dry_run,
                    once,
                    quiet,
                    chat_id,
                    date,
                    poll_seconds,
                },
            )
            .await
        }
        Command::DailyDigestPublish {
            apply,
            dry_run,
            digest_id,
            actor_agent,
        } => {
            daily_digest_publisher::run(
                &cli,
                daily_digest_publisher::PublishOptions {
                    apply,
                    dry_run,
                    digest_id,
                    actor_agent,
                },
            )
            .await
        }
        Command::XiaomanActivity {
            operation,
            payload_json,
            fixture_path,
            use_feishu_base,
            apply,
            dry_run,
        } => {
            xiaoman_activity::run(
                &cli,
                operation,
                payload_json,
                apply,
                dry_run,
                fixture_path,
                use_feishu_base,
            )
            .await
        }
        Command::RunXiaomanActivitySignalWorker {
            check_only,
            once,
            apply,
            batch_size,
            poll_seconds,
        } => {
            xiaoman_activity::run_signal_worker(
                &cli,
                xiaoman_activity::SignalWorkerOptions {
                    check_only,
                    once,
                    apply,
                    batch_size,
                    poll_seconds,
                },
            )
            .await
        }
        Command::RunXiaomanActivityPromotionStarterWorker {
            check_only,
            once,
            apply,
            batch_size,
            work_item_id,
        } => {
            operations::run_xiaoman_activity_promotion_starter_worker(
                &cli,
                check_only,
                once,
                apply,
                batch_size,
                work_item_id,
            )
            .await
        }
        Command::RunXiaomanActivitySendRequestStarterWorker {
            check_only,
            once,
            apply,
            batch_size,
            work_item_id,
            target_group_alias,
            target_group_id,
            message_text,
        } => {
            operations::run_xiaoman_activity_send_request_starter_worker(
                &cli,
                check_only,
                once,
                apply,
                batch_size,
                work_item_id,
                target_group_alias,
                target_group_id,
                message_text,
            )
            .await
        }
        Command::RunXiaomanActivityImageGenerationStarterWorker {
            check_only,
            once,
            apply,
            batch_size,
            work_item_id,
        } => {
            operations::run_xiaoman_activity_image_generation_starter_worker(
                &cli,
                check_only,
                once,
                apply,
                batch_size,
                work_item_id,
            )
            .await
        }
        Command::RunXiaomanActivityMaterialFollowupWorker {
            check_only,
            once,
            apply,
            poll_seconds,
        } => {
            xiaoman_activity::run_material_followup_worker(
                &cli,
                check_only,
                once,
                apply,
                poll_seconds,
            )
            .await
        }
        Command::RunOperationsIntake { socket_path } => {
            operations_intake::run(&cli, socket_path).await
        }
        Command::ConversationPolicyApply { stdin } => {
            conversation_policy::run_apply(&cli, stdin).await
        }
        Command::RunXiaomanPosterNotificationStarter {
            check_only,
            once,
            apply,
            batch_size,
            work_item_id,
        } => {
            poster_notification::run_starter(
                &cli,
                check_only,
                once,
                apply,
                batch_size,
                work_item_id,
            )
            .await
        }
        Command::XiaomanFeishuPosterPreflight { conversation_scope } => {
            poster_delivery::run_preflight(&cli, conversation_scope)
        }
        Command::RunXiaomanFeishuPosterDelivery {
            once,
            apply,
            dry_run,
            conversation_scope,
            notification_id,
        } => {
            poster_delivery::run_worker(
                &cli,
                poster_delivery::WorkerOptions {
                    once,
                    apply,
                    dry_run,
                    conversation_scope,
                    notification_id,
                },
            )
            .await
        }
        Command::XiaomanPosterReviewCallback { apply, dry_run } => {
            poster_notification::run_review_callback(&cli, apply, dry_run).await
        }
        Command::RunXiaomanPosterReviewCallbackIngress { socket_path } => {
            poster_notification::run_callback_ingress(&cli, socket_path).await
        }
        Command::OperationsWorkItemCreate {
            payload_json,
            apply,
            dry_run,
        } => operations::run_create(&cli, payload_json, apply, dry_run).await,
        Command::OperationsTextAnnouncementArtifactCreate {
            payload_json,
            apply,
            dry_run,
        } => {
            operations::run_text_announcement_artifact_create(&cli, payload_json, apply, dry_run)
                .await
        }
        Command::OperationsDailyCaseReportAutoPublishCreate {
            payload_json,
            apply,
            dry_run,
        } => {
            operations::run_daily_case_report_auto_publish_create(
                &cli,
                payload_json,
                apply,
                dry_run,
            )
            .await
        }
        Command::OperationsDailyCaseReportMediaUpload {
            payload_json,
            apply,
            dry_run,
        } => {
            operations::run_daily_case_report_media_upload(&cli, payload_json, apply, dry_run).await
        }
        Command::OperationsErhuaMorningBriefMediaUpload {
            payload_json,
            apply,
            dry_run,
        } => {
            operations::run_erhua_morning_brief_media_upload(&cli, payload_json, apply, dry_run)
                .await
        }
        Command::OperationsErhuaMorningBriefCardPublishCreate {
            payload_json,
            apply,
            dry_run,
        } => {
            operations::run_erhua_morning_brief_card_publish_create(
                &cli,
                payload_json,
                apply,
                dry_run,
            )
            .await
        }
        Command::OperationsErhuaMorningBriefNewsFetch {
            news_feed_url,
            news_feed_timeout_seconds,
            news_limit,
            news_recency_days,
            news_dedup_days,
            news_history_path,
        } => {
            erhua_morning_brief_news::run_news_fetch(
                &cli,
                news_feed_url,
                news_feed_timeout_seconds,
                news_limit,
                news_recency_days,
                news_dedup_days,
                news_history_path,
            )
            .await
        }
        Command::OperationsErhuaMorningBriefNewsRecord {
            date,
            titles_json,
            news_history_path,
            news_dedup_days,
        } => {
            erhua_morning_brief_news::run_news_record(
                &cli,
                date,
                titles_json,
                news_history_path,
                news_dedup_days,
            )
            .await
        }
        Command::DailyCaseReportCollectPreview {
            chat_id,
            start,
            end,
        } => daily_case_report::run_collect_preview_cli(&cli, chat_id, &start, &end).await,
        Command::DailyCaseReportAnalyzePreview => {
            daily_case_report_analyze::run_analyze_preview_cli().await
        }
        Command::DailyCaseReportNarrativePreview { style } => {
            daily_case_report_narrative::run_preview_cli(&cli, &style).await
        }
        Command::DailyCaseReportRenderPreview {
            template: _,
            width: _,
            narrative_file: _,
            image_format: _,
            html_path: _,
            output_path: _,
        } => daily_case_report_render::run_render_preview_cli(&cli).await,
        Command::RunDailyCaseReportAutoPublishWorker { once, apply } => {
            daily_case_report_cutover::run_worker(&cli, once, apply).await
        }
        Command::OperationsCapabilityList { use_db } => {
            operations::run_capability_list(&cli, use_db).await
        }
        Command::OperationsReadinessCheck { profile, strict } => {
            operations::run_readiness_check(&cli, profile, strict)
        }
        Command::OperationsRequestPlan { payload_json } => {
            operations::run_request_plan(payload_json)
        }
        Command::OperationsRequestSubmit {
            payload_json,
            apply,
            dry_run,
        } => operations::run_request_submit(&cli, payload_json, apply, dry_run).await,
        Command::OperationsWorkflowStart {
            payload_json,
            apply,
            dry_run,
        } => operations::run_workflow_start(&cli, payload_json, apply, dry_run).await,
        Command::OperationsArtifactReviewDecision {
            payload_json,
            apply,
            dry_run,
        } => operations::run_review_decision(&cli, payload_json, apply, dry_run).await,
        Command::OperationsGroupMessageConfirm {
            payload_json,
            apply,
            dry_run,
        } => operations::run_group_message_confirm(&cli, payload_json, apply, dry_run).await,
        Command::OperationsWorkbenchEventRecord {
            payload_json,
            apply,
            dry_run,
        } => operations::run_workbench_event_record(&cli, payload_json, apply, dry_run).await,
        Command::OperationsWorkbenchEventProcess {
            event_id,
            apply,
            dry_run,
        } => operations::run_workbench_event_process(&cli, event_id, apply, dry_run).await,
        Command::RunWorkbenchEventWorker {
            once,
            event_id,
            apply,
            dry_run,
        } => operations::run_workbench_event_worker(&cli, once, event_id, apply, dry_run).await,
        Command::OperationsWorkItemStatus { work_item_id } => {
            operations::run_work_item_status(&cli, work_item_id).await
        }
        Command::OperationsWorkflowSync {
            work_item_id,
            apply,
            dry_run,
        } => operations::run_workflow_sync(&cli, work_item_id, apply, dry_run).await,
        Command::RunWorkflowSyncWorker {
            once,
            work_item_id,
            apply,
            dry_run,
        } => operations::run_workflow_sync_worker(&cli, once, work_item_id, apply, dry_run).await,
        Command::RunCollaborationWorker {
            work_item_type,
            once,
            work_item_id,
            apply,
            dry_run,
            fixture_mode,
        } => {
            collaboration::run(
                &cli,
                work_item_type,
                once,
                work_item_id,
                apply,
                dry_run,
                fixture_mode,
            )
            .await
        }
        Command::RunHuabaosiImageGenerationWorker {
            once,
            work_item_id,
            apply,
            dry_run,
            fixture_mode,
        } => image_generation::run(&cli, once, work_item_id, apply, dry_run, fixture_mode).await,
        Command::HuabaosiImageGenerationPreflight => image_generation::run_preflight(),
        Command::HuabaosiFeishuArtifactMirrorPreflight => {
            huabaosi_feishu_artifact_mirror::run_preflight()
        }
        Command::HuabaosiFeishuArtifactMirrorObservationPreflight => {
            huabaosi_feishu_artifact_mirror::run_observation_preflight()
        }
        Command::HuabaosiFeishuPrimaryStorageRevalidate { artifact_id } => {
            huabaosi_feishu_artifact_mirror::run_primary_storage_revalidation(&cli, artifact_id)
                .await
        }
        Command::RunHuabaosiFeishuArtifactMirrorWorker {
            once,
            artifact_id,
            apply,
            dry_run,
            fixture_mode,
        } => {
            huabaosi_feishu_artifact_mirror::run(
                &cli,
                once,
                artifact_id,
                apply,
                dry_run,
                fixture_mode,
            )
            .await
        }
        Command::HuabaosiWecomShadowCapture => huabaosi_wecom_shadow::run(),
        Command::HuabaosiWecomPolicyPreview => huabaosi_wecom_policy::run(),
        Command::HuabaosiWecomCanaryPreflight => huabaosi_wecom_canary::run_preflight(),
        Command::HuabaosiWecomCanaryGateway { apply, dry_run } => {
            huabaosi_wecom_canary::run_gateway(apply, dry_run)
        }
        Command::QiweImageSendPreflight => qiwe_image_send::run_preflight(),
        Command::QiweImageSendStagingPreflight => qiwe_image_send::run_staging_preflight(&cli),
        Command::QiweImageSendProductionPreflight => {
            qiwe_image_send::run_production_preflight(&cli)
        }
        Command::RunQiweImageSendWorker {
            once,
            work_item_id,
            apply,
            dry_run,
        } => qiwe_image_send::run_upload_worker(&cli, once, work_item_id, apply, dry_run).await,
        Command::ProcessQiweImageSendCallback { apply, dry_run } => {
            qiwe_image_send::run_callback_processor(&cli, apply, dry_run).await
        }
        Command::RunQiweTextSendWorker {
            once,
            work_item_id,
            apply,
            dry_run,
            fixture_mode,
        } => qiwe_text_send::run(&cli, once, work_item_id, apply, dry_run, fixture_mode).await,
        Command::XiaomanRealActivityProductionEvidence {
            workflow_root_id,
            source_event_signal_id,
        } => {
            xiaoman_real_activity_evidence::run(&cli, workflow_root_id, source_event_signal_id)
                .await
        }
        Command::RunEvidenceWorker {
            once,
            work_item_id,
            apply,
            dry_run,
            fixture_mode,
        } => evidence::run(&cli, once, work_item_id, apply, dry_run, fixture_mode).await,
        Command::RunGroupMessageSendWorker {
            once,
            work_item_id,
            apply,
            dry_run,
            fixture_mode,
        } => group_message_send::run(&cli, once, work_item_id, apply, dry_run, fixture_mode).await,
        Command::RunWorkbenchMirrorWorker {
            once,
            work_item_id,
            apply,
            dry_run,
            fixture_mode,
        } => workbench::run(&cli, once, work_item_id, apply, dry_run, fixture_mode).await,
        Command::RunDailyDigestPublisherWorker {
            check_only,
            once,
            batch_size,
            poll_seconds,
            actor_agent,
        } => {
            daily_digest_publisher::run_worker(
                &cli,
                daily_digest_publisher::PublisherWorkerOptions {
                    check_only,
                    once,
                    batch_size,
                    poll_seconds,
                    actor_agent,
                },
            )
            .await
        }
        Command::GraphProjection {
            apply,
            dry_run,
            chat_id,
            limit,
        } => {
            graph_projection::run(
                &cli,
                graph_projection::GraphProjectionOptions {
                    apply,
                    dry_run,
                    chat_id,
                    limit,
                },
            )
            .await
        }
        Command::RawArchive {
            apply,
            dry_run,
            chat_id,
            limit,
        } => {
            raw_archive::run(
                &cli,
                raw_archive::ArchiveOptions {
                    apply,
                    dry_run,
                    chat_id,
                    limit,
                },
            )
            .await
        }
    }
}

async fn migrate(cli: &Cli) -> Result<()> {
    let database_url = cli.database_url_required()?;
    let pool = db::connect(database_url, cli.db_max_connections).await?;
    db::run_migrations(&pool).await?;
    println!("migrations applied");
    Ok(())
}

#[cfg(test)]
mod foundation_broker_lifecycle_tests {
    use super::*;
    use std::sync::{
        atomic::{AtomicBool, Ordering},
        Arc,
    };

    #[tokio::test]
    async fn disabled_broker_does_not_start_or_change_consumer_result() -> Result<()> {
        let started = Arc::new(AtomicBool::new(false));
        let observed = Arc::clone(&started);
        run_with_optional_task(
            false,
            async { Ok(()) },
            move || async move {
                observed.store(true, Ordering::SeqCst);
                Ok(())
            },
            "foundation_broker_exited",
            "foundation_broker_unavailable",
        )
        .await?;
        assert!(!started.load(Ordering::SeqCst));
        Ok(())
    }

    #[tokio::test]
    async fn broker_failure_leaves_consumer_running() -> Result<()> {
        let (ready, wait) = tokio::sync::oneshot::channel::<()>();
        run_with_optional_task(
            true,
            async move {
                wait.await?;
                Ok(())
            },
            move || async move {
                let _ = ready.send(());
                anyhow::bail!("live_gateway_unavailable")
            },
            "foundation_broker_exited",
            "foundation_broker_unavailable",
        )
        .await
    }
}
