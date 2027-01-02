# Changelog

All notable changes to this repository are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this
repository uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html) when packages
become versioned.

## [0.3.29](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.28...v0.3.29) (2027-01-02)


### Features

* **daily-news:** 支持可配置新闻来源、筛选与离线成稿 ([#829](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/829)) ([62f833a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/62f833afeb6d2641a4ac86bd7f6dea57fe4b4ea6))
* **erhua:** add verified private management through QiWe ([#814](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/814)) ([a1e6b6b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a1e6b6bade755fcd654cdb21579097603a8f49cd))
* **person-foundation:** 支持私聊引用确认与每日新闻权限委派 ([#837](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/837)) ([e706217](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e706217ae80396d59f5cfff9a1dc86dfb59c72be))
* **qiwe:** share text protocol evidence across Python and Rust ([#826](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/826)) ([9c8a151](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9c8a151beb85c9cada2e5f0357c988ff814d8fa0))
* **welcome:** 修复四老师企微连接争用并支持内部自动发卡和人工索卡 ([#813](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/813)) ([1cdc55d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1cdc55d07d224c8a95c5de71022df4cd09c71fdb))


### Bug Fixes

* **qiwe:** unify gateway and worker text delivery evidence ([#827](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/827)) ([b33fd4b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b33fd4bcc479b9450265b23f0eb7b00392f3b1a7))


### Refactoring

* **qiwe:** share text receipts across handoff, image intros and notifications ([#828](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/828)) ([dd8ef5c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/dd8ef5c82d05790866173e5c20365e79816996ea))


### CI / Deployment

* expand review coverage and isolate comment runs ([#819](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/819)) ([9612379](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9612379d63d044e15b296d68972bb11f0672d48f))
* speed up business tests with verified PostgreSQL templates ([#820](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/820)) ([6dd4a43](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6dd4a4343ef348632d7d7c8862ab37d277c9e783))
* validate PR descriptions early and select independent test suites ([#821](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/821)) ([b5e0b0a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b5e0b0a4d2915ecf17be9c7a187a2f7f80e1df2c))


### Documentation

* **architecture:** 统一三层架构与十项公共基础设施的职责边界 ([#838](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/838)) ([83eb0c8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/83eb0c802b8e1277c0768712524b10b682f49b54))
* **engineering:** establish capability development standard v1 ([#811](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/811)) ([5d840eb](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/5d840ebe5a9f713a59df821b37731555848b6fd2))
* **engineering:** 明确主管理员统一管理原则 ([#816](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/816)) ([6bf1d47](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6bf1d472a8eb944cd93d53272fa353e1454b339e))
* **engineering:** 明确最小必要复杂度原则并调整 PR-Agent 评审提示词 ([#836](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/836)) ([7bd5e32](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7bd5e323b6595ab9fdf1483ae2457547fbdebb74))


### Maintenance

* **pr-agent:** use compatible sampling for GPT-6.2 Sol reviews ([#815](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/815)) ([c928b36](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c928b360dfd3d2c9b7954cb93b700989c120e902))

## [0.3.28](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.27...v0.3.28) (2026-12-25)


### Bug Fixes

* **deploy:** guard Erhua ledger cutover for per-invocation workers ([#808](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/808)) ([141273c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/141273c345805d52c70a76254cfd41c80ab5ad13))
* **deploy:** preflight ledger permissions and verify the first cutover tool ([#810](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/810)) ([9dfd974](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9dfd9748f0bad4a67b46c913dca40eb81fa3042c))
* **deploy:** verify release impact before build and rehearse gateway recovery ([#805](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/805)) ([a6d7b66](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a6d7b662d5c3c7bcf680acbd1c171c40175b43a2))


### CI / Deployment

* automatically request checks on verified release PRs ([#809](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/809)) ([d4be2b1](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d4be2b115734f40b2177a2814cb23cafc1629308))
* consolidate delivery workflows and route checks by impact ([#806](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/806)) ([4567245](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4567245f5c5ed133cd4e04b48c01fd0f10eac116))

## [0.3.27](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.26...v0.3.27) (2026-12-19)


### Bug Fixes

* **comfort-reminder:** combine due areas and track comfort receipts independently ([#803](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/803)) ([5fbf69a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/5fbf69a6d4a3a55fcea514b7c178f71d47475b92))

## [0.3.26](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.25...v0.3.26) (2026-12-13)


### Bug Fixes

* **deploy:** bootstrap the v0.3.25 runner under exclusive locks ([#801](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/801)) ([93d9080](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/93d9080e9a9fa191eecd327d3e262d30eaaf62bd))
* **deploy:** restore polling before bootstrap dispatch intent ([#802](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/802)) ([b51e25c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b51e25ce4479b3236c6d2c7c8515afc2651dd8c0))


### Documentation

* **deploy:** record v0.3.25 preview and v2 runner bootstrap blocker ([#799](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/799)) ([fa7c04a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/fa7c04a477f69c43aca12ba3d42de3cf4170e5d8))

## [0.3.25](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.24...v0.3.25) (2026-12-12)


### Features

* **deploy:** verify release activation and distinguish production previews ([#797](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/797)) ([a182716](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a18271655e301c27efb1b78c766060a9bd742a40))

## [0.3.24](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.23...v0.3.24) (2026-12-12)


### Features

* **qiwe:** generate solitaire replies and reschedule approximate reminders ([e2b6b89](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e2b6b89f52a75f55f64863df5aa7b1bb76885fb4))
* **qiwe:** 二花接龙自然回复、约时提醒与自动改期 ([81a850e](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/81a850eb81cd94ad86699160724c3eda518e9cef))


### Bug Fixes

* **qiwe:** guard split reminder history and ground reply details ([fa3565f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/fa3565f25b02663ab57cab2c87b3b1969235fca0))
* **qiwe:** separate publication dates from quoted activity times ([fce3947](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/fce3947e96269e3e4a6101fd7e954977153918f9))


### Documentation

* **qiwe:** record Erhua v0.3.23 production cutover ([fc1796f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/fc1796f94c9dd500551d641add76e4bfbfc4055c))
* **qiwe:** record live solitaire follow-up acceptance ([87cff14](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/87cff14686f4d5cd58102b21a40ccf432b976074))
* **qiwe:** 记录二花 v0.3.23 生产切换 ([47d5796](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/47d5796cb5f2ef98add578056204da0ad29eeca2))

## [0.3.23](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.22...v0.3.23) (2026-12-10)


### Features

* **qiwe:** add Erhua activity mapping migration ([4f8bbd1](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4f8bbd1ec2656647359c8ffb50adbc0ac15dcdc9))
* **qiwe:** add Erhua activity mapping migration ([f164f2e](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f164f2eba05d77eaf90c26dff9763ea8880741be))


### Documentation

* **review:** record PR 792 review interruption ([0fe1ab9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/0fe1ab9bf28faf70e1925f67c2e129e81898ed5e))

## [0.3.22](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.21...v0.3.22) (2026-12-10)


### Bug Fixes

* **qiwe:** preserve diary fields when select validation is unavailable ([a87ddee](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a87ddee4f67b4c6fc9b4739b5c989cba75effd20))
* **qiwe:** validate Erhua activity diary select fields ([55455d3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/55455d3ef240c4faeca603c24ab7e40efc428f5a))
* **qiwe:** validate Erhua activity diary select fields ([d343890](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d34389021864a31c132846245cc5724c039155c6))

## [0.3.21](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.20...v0.3.21) (2026-12-09)


### Bug Fixes

* **qiwe:** exclude labeled rosters from location evidence ([a5ffc38](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a5ffc38c0ad0dc21c7c68ad38a10ecdc4d8165e4))
* **qiwe:** preserve diary source and write evidence-backed fields ([f75e3d8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f75e3d884f3322b76feb73f8100533e8d98ddd54))
* **qiwe:** record and remind on the first activity start ([bf8b755](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/bf8b755f669ad5e870509c31c64a4541b3df89f6))
* **qiwe:** 修复二花接龙首场识别、活动日记本写入与提醒 ([b4ebc65](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b4ebc65df4df8a0f75112fac3b3d1ea9c56dddd1))


### Documentation

* **ops:** record v0.3.14 deployment and welcome card preflight ([#787](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/787)) ([b266fff](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b266fff4af49c46d6046710c07d434d0c40094dd))
* **qiwe:** record v0.3.11 deployment and acceptance limits ([#786](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/786)) ([b631ba7](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b631ba7b2cd79877fcfe46eff5689d2e95345d01))

## [0.3.20](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.19...v0.3.20) (2026-12-04)


### Features

* **erhua:** send resident comfort invitations from administrator chat ([#784](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/784)) ([bb016d3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/bb016d3102075b3ac9b945be85f53defb39385fc))

## [0.3.19](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.18...v0.3.19) (2026-12-04)


### Bug Fixes

* **erhua:** allow comfort readings up to thirty minutes old ([#782](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/782)) ([08f8c29](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/08f8c29e826fdc7ffa88fe1743bbc2dc2fdf0d47))

## [0.3.18](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.17...v0.3.18) (2026-12-04)


### Features

* **erhua:** 舒适区群提醒带上测点实测温度 ([#780](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/780)) ([83901b1](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/83901b1823fee69009d66d153c74b02205751b44))

## [0.3.17](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.16...v0.3.17) (2026-12-03)


### Features

* **erhua:** manage comfort reminders from private chat ([#776](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/776)) ([eb18bbc](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/eb18bbc27711c56957e05403a06844e8c5b87f32))
* **resident-arrival:** 接通 Green PMS 排房事件与二花楼栋预告 ([#779](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/779)) ([0a1f70d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/0a1f70d983bb8f107440749fa554fe6b35706675))
* 新烟雾与一氧化碳报警分群通知，岸岸每次仅触发一次 ([#778](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/778)) ([9838ffb](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9838ffb85cf2ec3efa442f3caa5ca72fc3becc6b))

## [0.3.16](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.15...v0.3.16) (2026-12-02)


### Features

* **erhua:** 为秦托邦居民群启用舒适区域提醒 ([#774](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/774)) ([1f473b6](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1f473b6dafe62b1c79002944015467927f3b9bf0))

## [0.3.15](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.14...v0.3.15) (2026-12-02)


### Features

* **workflows:** allow area-specific temperatures in comfort drafts ([#773](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/773)) ([c5d0940](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c5d09405edfcf3c06d4c33708e2d142035ff717e))
* **workflows:** compare both areas in Erhua comfort reviews ([#772](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/772)) ([fb7b772](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/fb7b772f943659b5800442e2636dbb19c4b97b31))


### Bug Fixes

* **welcome-card:** isolate service configuration mount ([#770](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/770)) ([215ed6d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/215ed6de3dd36b36bfa490c1279738ee5f7c2cc1))

## [0.3.14](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.13...v0.3.14) (2026-12-01)


### Features

* **resident-arrival:** 支持二花排房预告与原卡补发 ([#768](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/768)) ([698c03d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/698c03d70a651157797744153860a5150ddfea28))
* **welcome:** 为四老师和岸岸分别配置单条办理范围 ([#764](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/764)) ([ab504ac](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ab504ac38b3226f2750ffc9a548fcf4d30979df9))


### Bug Fixes

* 修正二花历史曲线的临时上传入口 ([#766](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/766)) ([9764473](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/97644737e5f03a2453d48e4d4620bcf6a888af8d))
* 兼容涂鸦空窗和 Hermes 原生静默任务格式 ([#763](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/763)) ([5323296](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/53232968fdd2805d3d04839b02cc3bbbbf61214d))
* 核实二花私聊回图回执并统一三楼曲线名称 ([#767](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/767)) ([0f99e5a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/0f99e5a8dff9fc9c0cfafb2c23a339adcd803631))

## [0.3.13](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.12...v0.3.13) (2026-11-30)


### Features

* **deploy:** 欢迎卡片制作后台定向首装与回退 ([#762](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/762)) ([baa58cd](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/baa58cd1a868391019886ecbf4536ef1fd4b5640))
* **sensors:** 按区域回看温湿度历史 ([#758](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/758)) ([4ea0759](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4ea07597dcd9b6e2e542c914df48e550e6cd1cbc))
* 二花按区域静默判断舒适提醒 ([#761](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/761)) ([fb5eb5d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/fb5eb5dd09a1609a9af5fa496e7c179db49446c5))
* 四老师与岸岸独立授权共用入住欢迎卡 ([#760](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/760)) ([a12f68e](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a12f68ee4769484cba97a265fede0770fb80e291))
* 纳入共享环境传感器 Skill 和壁炉区报警工作流 ([#756](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/756)) ([6293f1a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6293f1a140599fd8d8fdf9f46354e637a34c9f22))


### Documentation

* archive cross-project coordination history ([#750](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/750)) ([c5060c1](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c5060c10e9fbdbcfc953281988658f6c1d65f262))
* **qiwe:** record Erhua v0.3.12 deployment and forwarding recovery ([#755](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/755)) ([1220e7e](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1220e7ea1f80bc3db0bce52d1ce56fb9aaf439b4))
* 开发交付模组清单与温湿度单项授权验收 ([#759](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/759)) ([a7e48eb](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a7e48eb19c95c0371f7ea82c2886fa74ce0687ca))

## [0.3.12](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.11...v0.3.12) (2026-11-06)


### Bug Fixes

* **qiwe:** anchor clock-only activities to their creation day ([#753](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/753)) ([19a5e24](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/19a5e24d2ef42ced9f5b8c4ed07996897e95aef8))

## [0.3.11](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.10...v0.3.11) (2026-11-05)


### Features

* **deploy:** add guarded foundation broker lifecycle ([#735](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/735)) ([4924b8e](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4924b8e6297b01b5ce1f5f6b26df0034b0c0a04e))


### Bug Fixes

* **deploy:** keep polling scheduled across recovery holds ([#747](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/747)) ([1a3ac98](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1a3ac98a53043975417ee80386e4578a2963e8c7))
* **qiwe:** resolve everyday activity times without contradictory acknowledgements ([#751](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/751)) ([72b1b32](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/72b1b325c221417706947d7a7477e49ecfccebff))


### Documentation

* adopt BMAD workflow ([#749](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/749)) ([72c5698](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/72c5698fdc90a20343d5fb3514acfbb5a74544b3))

## [0.3.10](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.9...v0.3.10) (2026-10-03)


### Bug Fixes

* **deploy:** emit unique bundle manifest targets ([#745](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/745)) ([d98c691](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d98c691c62600aab637038a623ecccd62bf550ac))

## [0.3.9](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.8...v0.3.9) (2026-10-03)


### Features

* **workbench:** prepare steward directory and knowledge access ([#734](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/734)) ([bbaeed0](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/bbaeed0525db4e4a6a3f11dc487f4f4b78d43eaf))


### Bug Fixes

* **deploy:** complete staged takeover closure and lock contract ([#744](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/744)) ([65764da](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/65764da12b4dca51a20207427a904337591db267))

## [0.3.8](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.7...v0.3.8) (2026-10-02)


### Bug Fixes

* **deploy:** repair staged takeover and inactive unit shutdown ([#740](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/740)) ([54d52b9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/54d52b9d262782b8e0600a22ea7ae33e762fa786))

## [0.3.7](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.6...v0.3.7) (2026-10-02)


### Bug Fixes

* **deploy:** recognize COS Resource in missing-object evidence ([#738](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/738)) ([3a589cc](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3a589cca1ce9605cb09998e231292006fe7688d0))

## [0.3.6](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.5...v0.3.6) (2026-10-02)


### Bug Fixes

* **deploy:** recover unstarted takeover without replay ([#736](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/736)) ([959b7ea](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/959b7eab1da980fd0507461ff05f65dca84dc610))

## [0.3.5](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.4...v0.3.5) (2026-10-02)


### Features

* **deploy:** guard management UI first setup window ([#729](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/729)) ([74899d4](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/74899d4191b810bc0cf5dc748c742c3b84aea0b5))
* **person-foundation:** save steward contacts and drain Erhua broker ([#733](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/733)) ([4b40cf8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4b40cf821cb292a03c0c89fc364cceea9a8eb334))
* **pms:** add host recovery and startup isolation checks ([#730](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/730)) ([ff168a1](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ff168a1261cb82d635c6d845ee614e7ebe1577d5))
* **workbench:** add searchable collaboration channel selection ([#731](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/731)) ([fe64665](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/fe6466506cd1f5d73bfacc79f102ff641ec364dc))

## [0.3.4](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.3...v0.3.4) (2026-09-29)


### Features

* **anan:** add scoped work-account business access ([#723](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/723)) ([f72077a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f72077aae6557790d7f5fb3791eb74b41c8ca5f4))
* **deploy:** wire management UI release lifecycle ([#728](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/728)) ([56f3cac](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/56f3cac5f13d326c9a1e42341fa37eb0b989db26))


### Bug Fixes

* **deploy:** harden runner takeover and mixed rollback ([#726](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/726)) ([3a84f2f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3a84f2fe9a079c79545b0b6d649c4255edbe2b4a))


### Documentation

* reassess v0.3.3 runner takeover recovery scope ([#724](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/724)) ([776644a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/776644a94ae8d65601fedd7cd16b89acff09cbd6))

## [0.3.3](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.2...v0.3.3) (2026-09-26)


### Features

* **anan:** integrate PMS operations and welcome confirmation ([#721](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/721)) ([470c450](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/470c4505dff745a48d2967b884de25436da527c6))
* **anan:** wire gated live authorization and PMS event intake ([#722](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/722)) ([70e7984](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/70e7984fab92ddab956009585212d0e9729767b5))
* **person-collaboration:** complete governed ontology UI ([70abd52](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/70abd52d6a5ff2dacf5db495e7da4539c98774df))
* **person-collaboration:** complete steward workspace and temporary review ([ee00407](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ee0040732d3dcebc5dc8ae7df86600bc78a8ec8c))
* **person-foundation:** complete scoped steward workspace and local welcome flow ([b42db0d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b42db0d8b8388c65dcf62c1f1fd41a7325298c5e))
* **person-foundation:** connect Erhua authority and local welcome runtime ([19957ef](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/19957ef21d5e9f0ec89b61a9c43088a538d82386))
* **workbench:** add local password login and account lifecycle ([#717](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/717)) ([6be9ac1](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6be9ac1dcf2d742dfa913a4be18716509ad7d7b6))


### Bug Fixes

* **ci:** restore Evans workflow and contract checks ([2d5a526](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2d5a526efd73011e70f3603d747d341de7cae884))
* **foundation:** isolate test fixtures and restore CI contracts ([7a99794](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7a99794c1b63706369d53448e0792266abafa183))
* **foundation:** repair CI setup and cross-platform revision checks ([39bf1c2](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/39bf1c2d1cd58f225028c0859351ef62089c3621))
* **person-collaboration:** complete scoped rule lifecycle and review ([759efe0](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/759efe0c6b7346d4145dca834e358567bbf18adb))
* **person-collaboration:** enable scoped personal rule settings ([b195194](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b1951943fc5d847e6665107b63eee02e9d8bd4ed))
* **person-collaboration:** scope workbench to current account ([85a274b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/85a274b2a8338975e14d028b3da84a9cda7fc6d9))
* **welcome:** preserve stored outcomes during executor downtime ([a128cf9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a128cf989f673d5655e8f44e8af9b1c8f3c3e2de))


### Documentation

* consolidate community ontology and first-batch handoff ([#719](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/719)) ([a2999e2](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a2999e28fbe8fa7ce327b85dbb50d283fe860509))
* **person-foundation:** close out local delivery and acceptance handoff ([4919708](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/49197085ee91054526726d85d66724ba26d580d3))


### Reverts

* **deploy:** restore restart ownership configuration ([3030d67](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3030d6746317849e62a694e121f77fb07f86f59e))

## [0.3.2](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.1...v0.3.2) (2026-09-17)


### Bug Fixes

* **deploy:** separate ordinary release targets from Hermes core upgrades ([#716](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/716)) ([e479475](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e479475b8ce23d000b4919b640a2f3d34c478ffe))
* **qiwe:** make activity reminder planning explicit and recoverable ([#714](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/714)) ([9b566de](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9b566de58b1a5704a86f9b5e1fe6f76a7065b760))

## [0.3.1](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.3.0...v0.3.1) (2026-09-16)


### Bug Fixes

* **ci:** install locked dependencies before deploy bundle build ([#708](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/708)) ([83d694f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/83d694f2c3bc21fd78a73d25da3197379e2a14d5))
* **deploy:** derive request expiry from creation timestamp ([#712](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/712)) ([6b79222](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6b792228b42f9e2a628323dac614caf8a08ef021))
* **qiwe:** support official gateway reconnect keyword ([#710](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/710)) ([16e8d56](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/16e8d56b98001579c6288ba13199b80d6d3dfc74))
* **release:** align release baseline with published v0.3.0 ([#711](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/711)) ([789a494](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/789a494554c5bd9d156be72cf94861d2c1f6c24c))


### Documentation

* **agents:** simplify existing instructions and reuse project guides ([#713](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/713)) ([c942013](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c942013286718f9d81c0db8f5d200d65eb798116))

## [0.2.177](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.176...v0.2.177) (2026-09-16)


### Features

* **foundation:** 集成人员组织工作台与本地欢迎流程 ([#704](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/704)) ([171e227](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/171e227222393a9e97112e6e5462b08161122867))
* **testing:** add local business tests and Allure reference workflow ([#702](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/702)) ([adb2920](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/adb29207b4e40739119c44a629a393e813192b7e))


### Bug Fixes

* **deploy:** deliver Hermes dashboard through versioned bundles ([#707](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/707)) ([20e5839](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/20e583904d880df62431489fa128dfa35e2bee1f))
* **hermes:** restore packaged runtime dependencies and prepare isolated recovery ([#706](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/706)) ([672199b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/672199b3171ba639ebc84919259e788c4e7c1ae4))


### Documentation

* define worktree creation and cleanup rules ([#705](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/705)) ([2dc2320](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2dc23202616fecabe426fd2b43a3e88561b9f8c2))

## [0.2.176](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.175...v0.2.176) (2026-09-11)


### Features

* detach Hermes core lifecycle for official updates ([15bc2c7](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/15bc2c7f443c1abec8a7faacc004136435749c88))
* detach Hermes core release lifecycle ([8faf142](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8faf1422e2e9365b2d508668f1427ddffbb9c126))
* migrate Silaoshi webhook action to durable bridge ([aecbe87](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/aecbe87751fa0f189ee9c876138d340068456598))
* move Huabaosi completion gate to plugin ([ee6e882](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ee6e882a90aacc7f5864222879e92a07aa78bde3))


### Bug Fixes

* align deploy preflight with archive hardening ([3827793](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3827793e833ce627333a5856df57df0d9c325031))
* omit legacy desktop temp fixture ([56259ce](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/56259cebbdf4cf5e4e8c028860299b689708c81e))
* omit macOS metadata from deploy archive ([eac8b39](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/eac8b3926e62774bc68621fd2baae317a5474533))
* preserve absent disabled WeCom config ([8410844](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/841084466eeafd9c550c8c063b9c6e487953da66))
* preserve runtime state during core detachment ([543215a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/543215a3aa54570a1c5df8a93904e5d84471bb9e))
* preserve Silaoshi bridge runtime access ([a1e6b27](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a1e6b278261fdf08499e3afe2bc86e8126de6d7f))
* strip extended attributes from deploy archive ([69104fd](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/69104fd76a0801fdb3756264ca0c15756df5aae0))
* support default Hermes profile layout ([9f329f2](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9f329f2345f836b61d3719c2733b84d4821ca785))


### CI / Deployment

* remove low-risk auto release ([3be6490](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3be6490aa2da9bc56348a9e43a01ef2939140d4f))
* streamline workflow validation triggers ([18fd113](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/18fd113dedbef90d996a349e499c8f4abcb1e642))
* streamline workflows and retire low-risk auto release ([#699](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/699)) ([56766b1](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/56766b103f9d34e672ff208aac02e8642c5dafc1))

## [0.2.175](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.174...v0.2.175) (2026-09-02)


### Documentation

* align Xiaoman daily report Rust contract ([#696](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/696)) ([7dadef2](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7dadef277f1dc8097db01b86c310026e839013bd))
* refresh Xiaoman Rust migration observation status ([#695](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/695)) ([28496e7](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/28496e7b64daba2862efb9332c999a7ac93cac9c))

## [0.2.174](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.173...v0.2.174) (2026-09-02)


### Features

* **space:** harden conversational self-extension rollout ([#697](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/697)) ([853dc25](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/853dc258c151a6ce04d90150723767fdbe892cac))


### Bug Fixes

* improve Erhua morning brief quality ([#694](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/694)) ([680e239](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/680e23936a11422fd55fa81a7d58a8b3484be167))


### Documentation

* clarify release sequence handling ([2d1a8cb](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2d1a8cbf774f449599a6831c0c12b58f0ff83633))
* clarify release sequence handling ([77cee4b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/77cee4bf2975fc75312d532ba352427608047393))
* refresh Xiaoman Rust migration status ([2815ab4](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2815ab46f2cc0efb3e34cda56f6242bb9af5abf0))
* refresh Xiaoman Rust migration status ([e271697](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e271697f02df11ec724bc2716cde32e2a7611556))

## [0.2.173](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.172...v0.2.173) (2026-08-28)


### Bug Fixes

* package Erhua cron apply scripts ([3c1ba87](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3c1ba8714553d2ecbe34b29032d6c0e85bd07fc0))
* package Erhua cron apply scripts ([45935cc](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/45935cc0b461d14169b2957b0ebab1b88f9978a9))

## [0.2.172](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.171...v0.2.172) (2026-08-27)


### Bug Fixes

* make Erhua cron apply executable ([38c079f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/38c079f1eb45e8be220108c4dad0c0ec7f26d17b))
* make Erhua cron apply executable ([3ecf5f4](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3ecf5f49ad094867e8f957d609003ef4a4990fa5))

## [0.2.171](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.170...v0.2.171) (2026-08-27)


### Bug Fixes

* wire Erhua activity cron apply ([d7a2e68](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d7a2e68e57945d866a0ce67421c672b7c10b5125))
* wire Erhua activity cron apply ([47a8b79](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/47a8b79f6b66068408f54c192985a7c0944b3486))

## [0.2.170](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.169...v0.2.170) (2026-08-27)


### Bug Fixes

* harden Hermes cron observations ([1ad4db2](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1ad4db20c207f1bc3b8436143e2ee99ab507b763))
* harden Hermes cron observations ([9f6ab1e](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9f6ab1e612a975435892a1a9466767dc0731b3cf))

## [0.2.169](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.168...v0.2.169) (2026-08-26)


### Bug Fixes

* **deploy:** pin coscli v1.0.9 installer ([8b7f803](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8b7f8030f852a98326684755be5247c6730d1c62))
* **deploy:** pin coscli v1.0.9 installer ([b27d0e7](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b27d0e7261ac3d823bd00b742ffb547a62571eab))

## [0.2.168](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.167...v0.2.168) (2026-08-26)


### Bug Fixes

* **deploy:** verify COS upload authoritatively via re-download sha256 ([#678](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/678)) ([050c36e](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/050c36e285aa5247dd6061dc366545620166d2b2))
* fallback daily report rasterization ([#680](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/680)) ([4882938](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/48829389d2855c22050d238a919b8ae0dfa4e37e))

## [0.2.167](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.166...v0.2.167) (2026-08-26)


### Bug Fixes

* **deploy:** tolerate coscli post-upload SHA256 read-back verify warning ([#676](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/676)) ([bff586f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/bff586fcd1ceccde2f492bb509da8bf485319073))

## [0.2.166](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.165...v0.2.166) (2026-08-26)


### Bug Fixes

* **deploy:** disable coscli post-upload CRC64 verification on COS upload ([#674](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/674)) ([e46c8b9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e46c8b9b190a327c32f73503d32f06c1c645a40d))

## [0.2.165](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.164...v0.2.165) (2026-08-25)


### Bug Fixes

* **hermes:** default-enable qiwe image-send intro-text flag in erhua env ([#672](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/672)) ([9417f05](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9417f05255d2aaa7d43bbb77e9952e7a0bf14d5e))

## [0.2.164](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.163...v0.2.164) (2026-08-24)


### Bug Fixes

* **qiwe:** pass intro-text flag through callback bridge env allowlist ([#670](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/670)) ([00bec59](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/00bec594f7dd1622da3d4c27f1ac43e4f8488d7f))
* **security:** drop hardcoded Feishu tokens and stale secret-bearing backups ([#671](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/671)) ([f43d28b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f43d28ba1c84eaef60529028b7054f2f98cd678d))
* **xiaoman:** render inline markdown bold/italic in roast long image ([#668](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/668)) ([6378e6a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6378e6a2baf9065dba5a0edf1a2065101a382dad))

## [0.2.163](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.162...v0.2.163) (2026-08-23)


### Features

* **deploy:** add one-shot to enable QiWe image-send intro text ([#667](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/667)) ([44afc2f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/44afc2f6784193e670ef8149e58fdbbca7e45337))
* **erhua:** add reviewed Hermes cron for weekly activity-recruitment broadcast ([#665](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/665)) ([a19779d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a19779d05e4e76b8d332dcc8fe29c759b3cd8749))


### Bug Fixes

* **erhua-morning-brief:** stop card-to-text fallback (Feishu SHA binding) + restore AI news fetch ([#664](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/664)) ([9f90c3c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9f90c3cd1f6db2542521753f71e46ff8a8979d60))

## [0.2.162](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.161...v0.2.162) (2026-08-21)


### Bug Fixes

* **erhua-morning-brief:** 新闻源新鲜度过滤 + 跨天去重（解决每天重复） ([#662](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/662)) ([41c5728](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/41c572875f2da72e48ccbb59e24cd63eba7656b2))
* **erhua:** pass explicit actor_agent=xiaoman in morning-brief activity preview ([#661](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/661)) ([1f40efa](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1f40efab9e4968960c6c6ac016965ec4c7328860))

## [0.2.161](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.160...v0.2.161) (2026-08-19)


### Bug Fixes

* **deploy:** allow deploy-runner to write xiaoman daily report state dir ([#660](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/660)) ([f8095e0](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f8095e035d5ce53bd6bf85e79141e5f68d0f0012))
* **sidecar:** bind Huabaosi Feishu release SHA into main sidecar ExecStart ([#657](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/657)) ([2985706](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2985706fecec52797d8557c22e774367dee7de8b))
* **sidecar:** harden resolve_release_path against profile build layouts ([#658](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/658)) ([2bcdb2f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2bcdb2f816b11270039b23c86d7856d7402118b2))

## [0.2.160](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.159...v0.2.160) (2026-08-19)


### Bug Fixes

* **sidecar:** include erhua morning brief card in Feishu delivery peek ([#655](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/655)) ([105c4d9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/105c4d90bd40079c6e6cbcadcc9443cee1535f57))
* **xiaoman:** restore daily report auto-publish after Rust cutover (rasterize path, output bounds, chat intro) ([#654](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/654)) ([e87573d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e87573db373638fd0381d040a3727015d24e29ef))

## [0.2.159](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.158...v0.2.159) (2026-08-19)


### Bug Fixes

* **erhua:** card caption instead of full brief in card-publish message_text ([#652](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/652)) ([2308f26](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2308f26249c220f3607f95ef7fd8a125efd46ddc))

## [0.2.158](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.157...v0.2.158) (2026-08-18)


### Bug Fixes

* **erhua:** gate text fallback on committed card send work item to prevent duplicate send ([#650](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/650)) ([ebd26cc](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ebd26ccfa540390352492f0172fcfc540c54b0dc))

## [0.2.157](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.156...v0.2.157) (2026-08-18)


### Features

* **sidecar:** cutover xiaoman daily case report to Rust pipeline ([#644](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/644)) ([4eb096b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4eb096b3433552f18146a949b67e06a473611de5))
* **sidecar:** Erhua morning brief sends a card image instead of plain text (media-upload unification PR 5) ([#648](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/648)) ([8ec3b4b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8ec3b4b208b2501b7d61a7b72b01e9d0ba74bd22))


### Bug Fixes

* **qiwe:** resolve solitaire relative time deterministically from first creation ([#649](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/649)) ([3e5eae8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3e5eae854d79ce295a22e00812baa13ffc5e2f89))
* **xiaoman:** keep legitimate * / _ in roast image names ([#642](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/642)) ([73b8eae](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/73b8eae8b1c5c9d06cbe9495b000b1ef1ab47cb1))


### Refactoring

* **sidecar:** parameterize QiWe image-send claim SQL behind one source table (PR 4) ([#647](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/647)) ([d273ba9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d273ba90726aa98454350ff316c2bee4c0ff1075))
* **sidecar:** unify Feishu image storage + shared HTTP media upload (media-upload unification PR 2+3) ([#645](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/645)) ([e9ae66c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e9ae66c176e57e5b10386f9652db27bc4c91dda2))
* **sidecar:** unify media identity primitives + Feishu image storage (media-upload unification PR 1+2) ([#638](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/638)) ([a8e6073](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a8e60731f490209af96454d1cc4cf99ed87e9a92))


### Documentation

* **plans:** add media-upload unification + erhua morning-brief card-send plans ([51b2f99](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/51b2f99c322334c5b2057dc9fb23968826eb201c))
* **plans:** add xiaoman daily case-report Rust cleanup plan ([#646](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/646)) ([666bd6b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/666bd6b3ff1cdd92a78eb3b296562fbd3427cc6a))

## [0.2.156](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.155...v0.2.156) (2026-08-18)


### Features

* **sidecar:** add daily case report Rust render module and HTML parity fixtures (PR 5) ([#637](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/637)) ([cf1de1f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/cf1de1faf86ab9b448b33cbd4c28257437e9dbc6))
* **xiaoman:** prepend dynamic chat intro before daily report image ([#636](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/636)) ([97fbbc4](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/97fbbc4a91c9ea2c0f9118b55d2a8e1569c8662c))


### Bug Fixes

* **deploy:** fetch tags with objects before git-tag fallback ([#635](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/635)) ([ccd5b9a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ccd5b9a70311a3b21619cd45817534dd32881488))
* **xiaoman:** fail closed on intro dedupe probe error ([#640](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/640)) ([0a14ef7](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/0a14ef7e8fe0d389c26890422ab080e1d9a41b8e))
* **xiaoman:** strip markdown emphasis from roast daily report image ([#641](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/641)) ([c52e4d7](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c52e4d78737629f68e47d6efbaf16609090c5c14))

## [0.2.155](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.154...v0.2.155) (2026-08-17)


### Bug Fixes

* **deploy:** retry releases API and fall back to git tags for previous release ([#633](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/633)) ([7a48969](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7a48969e3b8d6b9e2e26205a209f43216ebe1c1f))

## [0.2.154](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.153...v0.2.154) (2026-08-17)


### Bug Fixes

* **qiwe:** anchor solitaire relative time to first creation, not forward time ([#631](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/631)) ([e6ed4b6](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e6ed4b66d13f64710e8dde47ce8c7a19cdf5f6af))

## [0.2.153](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.152...v0.2.153) (2026-08-17)


### Features

* **deploy:** compile Huabaosi WeCom canary gateway into staging artifact ([#612](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/612)) ([a6fc0ed](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a6fc0edc210cbe8bb18b041f64dcf47999fec9ef))
* **erhua-morning-brief:** card-style poster with weather and 4-block structure ([#616](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/616)) ([7633e2a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7633e2ab686a3275694dc6ce5b84ff57aa0b89ae))
* **runtime:** add daily case-report collection preview command ([#615](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/615)) ([e8573ac](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e8573ac82c0cc636c05c82a4bf210f02915693b4))
* **sidecar:** add daily case report Rust analyzer (PR 3) ([#621](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/621)) ([8ff19fd](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8ff19fddd918e88402ee3ad6d9d957b2019465cc))
* **sidecar:** add daily case report Rust narrative (PR 4) ([#630](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/630)) ([755f30a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/755f30a83876dc02b27ffb3dea9f1d75d9dc6106))
* **xiaoman:** add send quality gate to daily report auto-publish worker ([#620](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/620)) ([1f94613](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1f946135f6ba8d51f59df95ceed9ac578fc6b5f2))
* **xiaoman:** roast daily report via Pillow + LLM failover + deterministic fallback ([#627](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/627)) ([b241798](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b241798d84c34d1d4244fd354eb69ba1fce80e4f))


### Bug Fixes

* **deploy:** accept canary feature in COS staging upload validation ([#613](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/613)) ([1d424dc](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1d424dcd067c9437f7c262750aa606903c5afa3a))
* log swallowed render/weather exceptions instead of failing silently ([#624](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/624)) ([0836fae](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/0836fae2594e90e45c1919b72484a405987f03dc))
* **qintopia-weather:** resolve shadowed exc in weatheralert HTTP error handler ([#628](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/628)) ([f787ed2](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f787ed2ffe91c8b3d8f1aeb778b922517f087b1c))
* **qiwe:** restore Py3.11 f-strings + move daily report to 09:00 ([#619](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/619)) ([3516bbf](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3516bbfc2b99e3bed0d161b4c3907193d293c752))
* **xiaoman:** accept canonical releases/current symlink in read-through validator ([#618](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/618)) ([3bb1b4b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3bb1b4bba96ce2fc19cc45de1b07c99823b60e92))
* **xiaoman:** align daily report 09:00 across Hermes cron, registry, and docs ([#622](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/622)) ([9fbd18c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9fbd18cc3f5d691ccfc5994e04476ff8e628801c))
* **xiaoman:** fail closed when no CJK font instead of tofu fallback ([#625](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/625)) ([675a86a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/675a86a6b1e6f9510e00e3595adb40e230df35df))
* **xiaoman:** honor image_format in Pillow render + catch all render errors ([#629](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/629)) ([afa00af](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/afa00af886e0d2ecd6f331332383ce193a4fcfd4))
* **xiaoman:** pin daily report window to completed calendar day + restore reasoning token budget ([#617](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/617)) ([43f6f2a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/43f6f2a2726d5f8636c27814e4e7ec4c774f6d0d))
* **xiaoman:** prevent Pillow canvas truncation and roast-template crash ([#623](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/623)) ([f764ee9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f764ee973d873699e8d2686e9e9c5cd2edf0bc61))
* **xiaoman:** render all suspects in the Pillow poster, not just the first five ([#626](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/626)) ([fb5fca3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/fb5fca3b0ac7975a13b124869bdba7b2238c74a0))


### Refactoring

* **workflows:** clean up Erhua morning brief internals ([#609](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/609)) ([06ed296](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/06ed296bd433c5d03e1307806efff258eebbecde))


### Documentation

* **plans:** archive completed Erhua morning brief cleanup plan ([#610](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/610)) ([433e651](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/433e6515c32a99a6ca4fd92b4683a1434e481c73))
* **plans:** draft Xiaoman daily case report Rust migration plan ([#614](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/614)) ([52b262c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/52b262cbd8853b793f547cf572a4e10a2a86eefd))

## [0.2.152](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.151...v0.2.152) (2026-08-16)


### Bug Fixes

* **workflows:** translate English RSS news for Erhua morning brief ([#607](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/607)) ([820fd8c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/820fd8ce55bfb8e5a23abd17e4dc14ac7209e244))

## [0.2.151](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.150...v0.2.151) (2026-08-16)


### Bug Fixes

* **sidecar:** force private 0700 mode on MCP render temp dir ([#605](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/605)) ([cae07b0](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/cae07b00ca05be3f4f116a0488f82df8726d4a9b))

## [0.2.150](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.149...v0.2.150) (2026-08-16)


### Features

* **deploy:** manage daily case report MCP config keys through reviewed apply ([#603](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/603)) ([a482d08](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a482d0836c4c3b6cc8eef914ce75a4d5eb76c6b3))

## [0.2.149](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.148...v0.2.149) (2026-08-16)


### Documentation

* **deploy:** add on-demand daily case report MCP verification step ([#601](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/601)) ([5e544f9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/5e544f9a3a1245b139234b7217ecaec0bfcf7b7b))

## [0.2.148](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.147...v0.2.148) (2026-08-16)


### Features

* **qiwe:** read forwarded chat-record (mixed) content for dispatch (P1) ([#595](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/595)) ([d23e424](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d23e424304e1784c96c237cd7391dc16de926fe9))
* **sidecar:** add daily case report generate MCP tool ([#600](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/600)) ([410120f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/410120f4a2d8bad565644cff47c398a67ccc1243))


### Bug Fixes

* **hermes:** switch erhua default model to gpt-5.2 ([#597](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/597)) ([5a02245](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/5a02245a8d504c2dda81b08f9241a4e3f5a024f3))
* **skills:** soften xiaoman activity copy for unconfirmed fields ([#599](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/599)) ([46c788d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/46c788d890bc9eed81e7def266561d8cb0af3cb0))


### Refactoring

* **workflows:** split daily case report into package modules ([#598](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/598)) ([211ff47](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/211ff4734b4c0541f5ea2b046fd238a03dd820d4))

## [0.2.147](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.146...v0.2.147) (2026-08-15)


### Bug Fixes

* **deploy:** include storage-backend repair script in deploy bundle ([#594](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/594)) ([43b7611](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/43b76111e3477d6b6c00cc729a769a329636ac66))
* **qiwe:** fall back clearly when a quoted message text is unreadable ([#592](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/592)) ([1f8221c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1f8221cbac52bd381fd7ae1d7de055576b1e4146))

## [0.2.146](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.145...v0.2.146) (2026-08-15)


### Bug Fixes

* **deploy:** add xiaoman daily case report storage backend repair one-shot ([#590](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/590)) ([1be9dfc](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1be9dfc45d133b6e9368e09f71599112d96db4fe))

## [0.2.145](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.144...v0.2.145) (2026-08-15)


### Bug Fixes

* repair Xiaoman daily target group id one-shot ([#588](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/588)) ([70716c4](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/70716c4263e2f3e2277fdbf41c8ab562753a7c97))

## [0.2.144](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.143...v0.2.144) (2026-08-15)


### Bug Fixes

* repair Xiaoman daily chat id one-shot ([#586](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/586)) ([abf48e8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/abf48e8fdca1530d4f2e41382f2fc2c9b63a9c7e))

## [0.2.143](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.142...v0.2.143) (2026-08-15)


### Bug Fixes

* repair Xiaoman daily read-through one-shot ([#584](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/584)) ([2460fc5](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2460fc54a3f00d8e793e252fb1bebdfe02b3d440))

## [0.2.142](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.141...v0.2.142) (2026-08-15)


### Bug Fixes

* repair Xiaoman daily approval one-shot ([fc2c573](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/fc2c573ece5946615b21e5c68fd0928bb2787b65))
* repair Xiaoman daily approval one-shot ([915737a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/915737a5aa8b5cb34ae6f3d477b0c083d8be79bc))


### Maintenance

* rerun ci after pr body fix ([3202ef7](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3202ef7b0e0cb0c16448694be3dead2869adda2b))
* rerun ci for PR body ([0703a7f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/0703a7fc64eb7f031a39d3e63623198ed3c66cfd))

## [0.2.141](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.140...v0.2.141) (2026-08-15)


### Bug Fixes

* **deploy:** bound release deploy history lookup ([#579](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/579)) ([ab1c7c3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ab1c7c3af194346cf5077cd5c2e9a6b444b0211e))
* repair Hermes daily worker cutover ([#581](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/581)) ([4b14264](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4b14264da7f5477156ce070fa98c659cf94a31d4))

## [0.2.140](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.139...v0.2.140) (2026-08-14)


### Bug Fixes

* **deploy:** observe Hermes snapshot as ubuntu ([#577](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/577)) ([765c6b5](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/765c6b5af157674b14aab1cbe9a7edebcdfe436d))

## [0.2.139](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.138...v0.2.139) (2026-08-14)


### Bug Fixes

* surface daily backfill precheck failures ([#575](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/575)) ([a7ae55d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a7ae55dc4972ce0290fba32d0c05fb5be5f15be0))

## [0.2.138](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.137...v0.2.138) (2026-08-14)


### Bug Fixes

* surface deploy smoke safe failure detail ([#573](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/573)) ([db8492d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/db8492dc3e8a6e6cc0d76322208c6359096e5d1b))

## [0.2.137](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.136...v0.2.137) (2026-08-14)


### Bug Fixes

* run release checks from promoted deploy bundle ([#570](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/570)) ([e566620](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e5666204d8a957ea055323f1871142544538d96b))

## [0.2.136](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.135...v0.2.136) (2026-08-14)


### Bug Fixes

* keep Xiaoman daily backfill valid after Hermes cutover ([#568](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/568)) ([c8cff3c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c8cff3ca57910f5a4e27e8373f6c8dcebdb04083))

## [0.2.135](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.134...v0.2.135) (2026-08-14)


### Bug Fixes

* gate Erhua profile smoke to activation ([#566](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/566)) ([6d13ad7](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6d13ad7ebbea44b0e1da46d659f6e007d8a7b97c))

## [0.2.134](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.133...v0.2.134) (2026-08-14)


### Features

* **erhua:** add group-isolated CSV workspaces ([#564](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/564)) ([cf460d2](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/cf460d24d06f1e5c0aa69d62b50b80dbeff9b336))


### Bug Fixes

* enable erhua wecom profile boundary ([#565](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/565)) ([f5cb219](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f5cb2191b3efbef63bb745c4e4c61b6ac1a54efc))
* install Hermes cron wrappers profile-locally ([#561](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/561)) ([62bbbbf](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/62bbbbf38c8a65c5c6468ab5f467f4bd5f294e50))
* normalize hermes wrapper ownership ([#563](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/563)) ([85c3df0](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/85c3df0c0f036aae0896191c410887dce7f0756a))

## [0.2.133](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.132...v0.2.133) (2026-08-13)


### Bug Fixes

* accept legacy Hermes cron envelopes in parity smoke ([#559](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/559)) ([2b5c482](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2b5c48260bfde7322f37f6db6a25e47c54c6502d))

## [0.2.132](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.131...v0.2.132) (2026-08-13)


### Bug Fixes

* refresh Erhua legacy cron retirement hash ([#557](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/557)) ([533b719](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/533b719a7999c5b90e4ad9101334b4afb6369859))

## [0.2.131](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.130...v0.2.131) (2026-08-13)


### Bug Fixes

* enforce image-first Xiaoman daily report delivery ([#551](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/551)) ([9dacdc4](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9dacdc40dff0e67ed26ffb18f0a7b7838760351a))
* harden Xiaoman daily report reference delivery ([#556](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/556)) ([278050a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/278050a6626f8b4e7452bbd2b9f632036456abf8))
* mirror wx-cli media review slots ([#554](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/554)) ([563bfec](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/563bfec79472d517548b1ed941cd29d3d8eb0e92))
* preserve image-first Xiaoman daily report evidence ([#553](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/553)) ([0230877](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/02308775e48425e30c6e229bae04a07eeadfbcc7))


### Documentation

* record daily report media evidence gates ([#555](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/555)) ([17d2f0b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/17d2f0b3cb15fed0a89cee15c46ea633511c1a2e))

## [0.2.130](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.129...v0.2.130) (2026-08-13)


### Bug Fixes

* allow degraded Erhua morning brief news ([#546](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/546)) ([e2b2886](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e2b288605a2b1b78fd2264e757ea72ffccc0f6a5))
* block internal wording in Erhua morning brief ([#548](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/548)) ([62b775a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/62b775a0a884ce348dc819e487a789945ce11eab))
* harden Erhua morning brief wording boundary ([#549](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/549)) ([9447acc](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9447acc51c796f3fed335b6489ba5a8c06c21f0c))

## [0.2.129](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.128...v0.2.129) (2026-08-13)


### Features

* finalize Xiaoman daily creative profile review draft ([#545](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/545)) ([540c1de](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/540c1def7e497f9941a26b5626ea821a88dbf937))
* reuse reviewed creative profiles in xiaoman daily report ([#543](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/543)) ([f47dc49](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f47dc4993e1f276771ae7af7f245e21bbde8283a))

## [0.2.128](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.127...v0.2.128) (2026-08-12)


### Features

* complete xiaoman daily profile migration ([74ca767](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/74ca76700aedd3785e370b2c076021346b410387))

## [0.2.127](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.126...v0.2.127) (2026-08-12)


### Bug Fixes

* sanitize Hermes snapshot baseline sync failures ([c28afd5](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c28afd578e0196ec676b718ef0fc4bb1367d3d19))

## [0.2.126](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.125...v0.2.126) (2026-08-12)


### Bug Fixes

* run Hermes snapshot one-shot through ubuntu user systemd ([f7e237c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f7e237cc45c2d370a278379336cf1d21e8a7369d))

## [0.2.125](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.124...v0.2.125) (2026-08-12)


### Bug Fixes

* allow Hermes cron snapshot one-shot requests ([edcad5a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/edcad5a09cfd29b0f7d250b17787a1d12bbd159e))

## [0.2.124](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.123...v0.2.124) (2026-08-12)


### Features

* add Xiaoman creative profile candidates ([7290bc2](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7290bc2562cbdaeee9ae7927646ea71548bda3a2))
* add Xiaoman daily private review bundle ([#534](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/534)) ([dddc54d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/dddc54dc1b1d6362701722279d8502b518777ab6))
* deepen Xiaoman daily character universe ([bd8f11a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/bd8f11a83b9a6d51e44e57753155e6b96ef6219a))
* deepen Xiaoman daily character universe ([09fc64f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/09fc64fee9dec8370bed50aeb3da1e0d10830c73))
* reshape xiaoman daily report narrative style ([#531](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/531)) ([eed5f1c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/eed5f1c4d2192205a341c961707578385d18355e))


### Bug Fixes

* add Hermes cron snapshot bootstrap one-shot ([#530](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/530)) ([d6f91e8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d6f91e8269c64a94dcd5840081ad4fb45759ca06))

## [0.2.123](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.122...v0.2.123) (2026-08-12)


### Bug Fixes

* make Xiaoman Hermes cron install idempotent ([#528](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/528)) ([d5ce4d3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d5ce4d33d79c051ce5aaffd68203f30d09249afb))

## [0.2.122](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.121...v0.2.122) (2026-08-12)


### Bug Fixes

* normalize Erhua Hermes cron schema ([0ffd6b2](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/0ffd6b2963c4d46878392b2ace1ff3118fcddba3))
* normalize Erhua Hermes cron schema ([4e9b366](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4e9b3667a16262d5f8722fde9237d51ff2799add))

## [0.2.121](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.120...v0.2.121) (2026-08-11)


### Features

* upgrade xiaoman daily character universe ([3fcde09](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3fcde09890e542ea805005af1b8a72537b2a875a))


### Bug Fixes

* accept larger Hermes cron live parity payloads ([9500019](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/950001991449b730a1e2bef87a097e360e153280))
* accept larger Hermes cron live parity payloads ([3c7e578](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3c7e5783665cdc6fe69533d9445a0d49d4560778))

## [0.2.120](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.119...v0.2.120) (2026-08-11)


### Bug Fixes

* harden Hermes cron snapshot sync ([#522](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/522)) ([fd6825c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/fd6825c615321bcace75d053e08fc0f167852c6b))

## [0.2.119](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.118...v0.2.119) (2026-08-11)


### Features

* add Hermes cron observation targets ([65f7cd3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/65f7cd3451703f2221a981941e3ceb61bc694209))

## [0.2.118](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.117...v0.2.118) (2026-08-11)


### Bug Fixes

* prepare deploy runner snapshot path ([#518](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/518)) ([5d515d5](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/5d515d50591d94d2dc3c434fd86b100af3c12044))


### Documentation

* track Hermes cron production status ([#516](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/516)) ([9ca8f31](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9ca8f316b9e63fc8a1922f58c6b8e2803e4a5a53))

## [0.2.117](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.116...v0.2.117) (2026-08-11)


### Bug Fixes

* normalize deploy runner write paths ([#514](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/514)) ([ed59579](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ed59579957d3240ebaef4f57857d54bebe72e373))

## [0.2.116](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.115...v0.2.116) (2026-08-11)


### Bug Fixes

* allow Hermes cron snapshot writes ([#512](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/512)) ([011fdc3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/011fdc351e967b3461c12ff67bd894e391f0a87c))

## [0.2.115](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.114...v0.2.115) (2026-08-11)


### Bug Fixes

* surface safe Hermes cron apply failures ([#510](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/510)) ([224b521](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/224b521d2c987edc143ec4bdced5e57292e20ba7))

## [0.2.114](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.113...v0.2.114) (2026-08-11)


### Bug Fixes

* make Hermes cron apply scripts executable ([#508](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/508)) ([31f7d64](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/31f7d641f9b484f34e65d0829f74da59b1574366))

## [0.2.113](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.112...v0.2.113) (2026-08-11)


### Features

* add production hermes cron apply runner ([#507](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/507)) ([8945124](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8945124ad55ad4bad2c7216be0c0a5f312e7ac70))


### Bug Fixes

* align worker-run observation with hermes cron ([#505](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/505)) ([f426017](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f426017c852acc6ed1d554a9b64ffd90d303bbc4))

## [0.2.112](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.111...v0.2.112) (2026-08-11)


### Features

* add operations control plane mcp ([#503](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/503)) ([357c217](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/357c2173c81ff36a1fbcedbe7877fb9968d41de6))
* add xiaoman activity skill boundary ([#502](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/502)) ([ba83626](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ba8362669d8dc90cdddebbc66766bef354d2eb8a))
* **hermes-cron:** move Xiaoman daily case report auto-publish to Hermes cron (task 4) ([#496](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/496)) ([a398625](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a39862501f1d437acb68d0f84ee2f6995c83f22e))
* **hermes-cron:** move Xiaoman Monday weekly preview to Hermes cron (task 1) ([#495](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/495)) ([f503267](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f503267ea33f3937da7e0c7d7de9d31c10320d52))
* **hermes-cron:** move Xiaoman Saturday 10:00 weekly recruitment to Hermes cron ([#492](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/492)) ([f5fbb29](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f5fbb29d24b5d126529b8d049664e2ec0ccadc27))
* migrate Erhua morning brief to Hermes cron (task 5) ([#493](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/493)) ([a6da037](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a6da037f40aef7a833a6740de9ac1a5e14bb635e))
* migrate Sunday plan confirmation to Hermes cron (task 3) ([#490](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/490)) ([231496c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/231496c4c39e0758fa3ea216f5a0c6649f34775c))


### Bug Fixes

* **hermes-cron:** reject origin routing field drift on enable ([#498](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/498)) ([f4b8fc9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f4b8fc9521a3b6fb4ebea72a7ab7d0676e91a937))
* **hermes-cron:** verify delivery boundary on weekly recruitment enable ([#497](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/497)) ([8b66622](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8b666222cd2f7de34dd58cbab22724eee0129349))
* move collab direct calls to control plane ([#504](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/504)) ([7232c1f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7232c1ff3a10a835c4862604c071f2712d8ba427))
* pin Hermes cron delivery boundary and release SHA binding ([#494](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/494)) ([bf3fc3f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/bf3fc3f609952ef8e3bb0e35c9296ba1a2b1e7e6))
* read xiaoman announcement records once ([#501](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/501)) ([257f47f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/257f47fca116220c9a6c4c13f607327c74b972cb))


### CI / Deployment

* guard hermes cron recurrence drift ([#500](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/500)) ([ad87d88](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ad87d8821545d02ff767556f230651fb3e0efaea))


### Documentation

* align recurring agent tasks with hermes cron ([#499](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/499)) ([d4cfbb4](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d4cfbb43ebc0f862faec0694c13a0b6085acc590))

## [0.2.111](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.110...v0.2.111) (2026-08-10)


### Features

* add bounded xiaoman feishu field write-back ([#486](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/486)) ([025369d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/025369d043aa268ff8be3857481164dfa42b399c))
* pass through xiaoman activity table fields behind reviewed denylist ([#483](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/483)) ([a23c6ce](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a23c6ceae487d1d9c08d375d2257e58c2564613c))
* restore Hermes cron as timer source of truth (task 0) ([#487](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/487)) ([53347c6](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/53347c69c915f25b843069a4be8f0606ed946f6e))


### Bug Fixes

* **context:** answer public source recommendations with candidates first ([#489](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/489)) ([652864e](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/652864ead1abdbc788612bac825de2e59a746b88))

## [0.2.110](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.109...v0.2.110) (2026-08-10)


### Bug Fixes

* **context:** enrich answer_context_prepare with public source lookup plan ([#484](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/484)) ([e9aa0cc](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e9aa0cc24e7a69c49c5e2ad4fb124b2268a5e246))

## [0.2.109](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.108...v0.2.109) (2026-08-10)


### Bug Fixes

* record pre-trigger worker-run state as not_started evidence ([#481](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/481)) ([c6bfa91](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c6bfa91a9355d3fb0240b5adcf92e8cf4820ca40))

## [0.2.108](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.107...v0.2.108) (2026-08-10)


### Features

* add production worker-run evidence observation targets ([#480](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/480)) ([20374d3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/20374d327b05387b9896b21e3a2651288030fb08))


### Bug Fixes

* **qiwe:** enforce public source reply directives ([dfa5df0](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/dfa5df0fa055f1d658cfced6968937135910944b))
* sanitize Erhua roster audit coverage samples ([#479](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/479)) ([938e40f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/938e40f1cf8dc9199d171b591177fb878f9e885e))

## [0.2.107](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.106...v0.2.107) (2026-08-10)


### Features

* add production runtime one-shot workflow ([de2ed51](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/de2ed51a7691dbb53d5b07dcab71745319ab6b6c))

## [0.2.106](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.105...v0.2.106) (2026-08-10)


### Features

* add Erhua member roster audit evidence ([#469](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/469)) ([8c40302](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8c40302cb4deffa8060081711211800e241b1c85))
* add production runtime observation ([#471](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/471)) ([ec7ad2b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ec7ad2b89ae903020e856da188d27e84645684fb))


### Bug Fixes

* **context:** improve Erhua public recommendation guidance ([2872751](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/287275166ba6b92c6f8a8378e2522e21a35ae7d6))
* require bilingual AI news in Erhua brief ([#474](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/474)) ([8c756ab](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8c756ab601d1bd104e573e542caa7fa339f054fa))
* sanitize production observation evidence ([#473](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/473)) ([1b63943](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1b63943fef35438f1a59245094d6ccbe2b71e2c1))

## [0.2.105](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.104...v0.2.105) (2026-08-10)


### Bug Fixes

* avoid completion person ref false positives ([#464](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/464)) ([938e0f8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/938e0f8d16c9b4fed3ecd5dbbf789d4fe33e7aaa))

## [0.2.104](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.103...v0.2.104) (2026-08-10)


### Bug Fixes

* broaden Erhua running profile signals ([3c716ba](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3c716ba009916b1fd86014c0fe587a2a50e60c4d))

## [0.2.103](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.102...v0.2.103) (2026-08-10)


### Bug Fixes

* truncate QiWe text send previews safely ([#465](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/465)) ([6578aad](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6578aad8d0e1137d2237e35659d29952769ffd61))

## [0.2.102](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.101...v0.2.102) (2026-08-10)


### Bug Fixes

* avoid canary person ref false positives ([427aa6a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/427aa6ada027b27fa8ded48586f236f186e627ba))
* **context:** require public sources for Erhua recommendations ([#452](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/452)) ([839ae04](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/839ae04e1ebf5e60abeedb70794a4e1e66bc5365))
* repair QiWe text send claim ([275f295](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/275f29538753a61f880b7404d9388cf4d468a1af))
* repair QiWe text send claim ([24b5d6f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/24b5d6fff75bb9858029e1fb985f484417799ce4))
* satisfy Erhua profile clippy baseline ([d3f7486](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d3f7486c88d72e7b34c06fe0c67cc5bbc403504d))
* seed erhua member baseline profiles ([c734a30](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c734a304bec7adef3cf6c31c0dadc93775ffff72))
* seed erhua member baseline profiles ([407141d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/407141d4b7143efc3a0610a008e2f002251d6e3b))

## [0.2.101](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.100...v0.2.101) (2026-08-10)


### Bug Fixes

* refresh xiaoman legacy cron reviewed hash ([#458](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/458)) ([ecfedfb](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ecfedfba92486411eeebf5c43752470ee6de3560))
* retain qiwe speaker identity proof ([67a81c5](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/67a81c5993dd5ddaa87b71ac472b5bddbe43e15d))

## [0.2.100](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.99...v0.2.100) (2026-08-10)


### Features

* add erhua member recognition production flow ([4673071](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/46730716416288a7180a46d8699524fbb5f2c71b))


### Bug Fixes

* retain unsafe display recognition proof ([5a4278c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/5a4278c4959efaedb78096e33aaccb68e28e24f0))


### Maintenance

* sync remote release branch ([d0f478c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d0f478cee74ab2f9e023b584cd5f2fefc2c1e1ed))

## [0.2.99](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.98...v0.2.99) (2026-08-10)


### Bug Fixes

* update xiaoman legacy cron reviewed hash ([#451](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/451)) ([83e5f36](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/83e5f3650efa1363c5623a841daf596193def3a2))

## [0.2.98](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.97...v0.2.98) (2026-08-10)


### Features

* enable erhua morning brief auto publish ([dcffa65](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/dcffa6562b407e40d5fe4a47f4384805cf28fba9))

## [0.2.97](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.96...v0.2.97) (2026-08-09)


### Bug Fixes

* **workflow:** require sourced daily report content ([7248455](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7248455cd1ec55fc19a6bc4823b3f2454071b1ac))

## [0.2.96](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.95...v0.2.96) (2026-08-09)


### Bug Fixes

* emit xiaoman legacy cron hash mismatch evidence ([22793f2](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/22793f2cf048af3615f86cf2f6ecf67fc518e3c2))

## [0.2.95](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.94...v0.2.95) (2026-08-09)


### Bug Fixes

* add xiaoman plan table url probe ([#445](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/445)) ([8dd4f65](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8dd4f6514705ffc3ddf1fe6c4bfa0dbcb448f14c))

## [0.2.94](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.93...v0.2.94) (2026-08-09)


### Features

* **xiaoman:** refresh daily report and schedule ([#442](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/442)) ([02df3ac](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/02df3ac82b9b8f28e9f47e1c8fbd79e176e46c78))


### Bug Fixes

* allow Xiaoman read-through on root-owned releases ([#441](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/441)) ([1256c45](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1256c45392a80e48810798f568f7365cee58fd8e))

## [0.2.93](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.92...v0.2.93) (2026-08-09)


### Bug Fixes

* **deploy:** bound erhua journal observation window ([9d17af6](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9d17af6986f77a70da3e67cd2501109ab255f14d))

## [0.2.92](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.91...v0.2.92) (2026-08-09)


### Bug Fixes

* **deploy:** update erhua legacy cron hash ([c5ec000](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c5ec000eee5bb16cdbafa81b4fbf8f5cb4cac76f))

## [0.2.91](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.90...v0.2.91) (2026-08-09)


### Bug Fixes

* **deploy:** expose erhua cron hash evidence ([7a12369](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7a12369de7f44957a38fc8a94e62d4aefa90f2e1))

## [0.2.90](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.89...v0.2.90) (2026-08-09)


### Bug Fixes

* bind daily report Feishu release env ([fbb9862](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/fbb9862cab70c7cfd57f0a4eaf9a0c0a46f79aed))

## [0.2.89](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.88...v0.2.89) (2026-08-09)


### Bug Fixes

* **deploy:** allow xiaoman cron retirement writes ([a66c350](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a66c3507cd5b970e14c4bd343d555fb786bd50f6))

## [0.2.88](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.87...v0.2.88) (2026-08-09)


### Features

* add xiaoman daily report backfill ([#427](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/427)) ([759cb0b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/759cb0b8677b0d1befe2c46024a434a59b41718c))


### Bug Fixes

* allow xiaoman cron retirement writes ([#429](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/429)) ([5cca0b7](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/5cca0b783ad53ea472eed57201d5e6f3b07f5a8d))
* fall back to psql for daily report reads ([78fb75a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/78fb75ad53de408660157b9d2cc8a3b2dfc1426b))
* preserve qiwe group cron delivery ([7d87944](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7d879449213f54f40ea676f45b2ee3c43d06482b))

## [0.2.87](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.86...v0.2.87) (2026-08-09)


### Bug Fixes

* support daily report production runtime fallback ([#423](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/423)) ([2dd419f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2dd419f8b87e511762e2dccfab634cae375b7439))

## [0.2.86](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.85...v0.2.86) (2026-08-09)


### Features

* **deploy:** add production legacy cron retirement requests ([29d4ad3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/29d4ad3253e85392aa280769cb98626ba13d637a))


### Bug Fixes

* update xiaoman legacy cron retirement hash ([#420](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/420)) ([c283e97](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c283e977312a49e742782592258905d80317319f))

## [0.2.85](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.84...v0.2.85) (2026-08-09)


### Bug Fixes

* reject daily report Feishu artifact id drift ([5f80c26](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/5f80c260ad460787d134edd4103840d2fac12fdc))

## [0.2.84](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.83...v0.2.84) (2026-08-09)


### Bug Fixes

* **xiaoman:** gate instant query summaries ([#416](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/416)) ([d83f5af](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d83f5afd7dda28c9e9e3c2bb4a877f74a4baa97d))

## [0.2.83](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.82...v0.2.83) (2026-08-09)


### Features

* **xiaoman:** reply with inline conclusion for instant queries ([#414](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/414)) ([e2bc7b5](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e2bc7b579e67a75efca88e1c35fc21a6c4e22357))


### Bug Fixes

* enforce weekly loop read-through config ([#415](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/415)) ([aa5918b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/aa5918bac0cafecdb57ebc22555b4f773b85a103))
* require xiaoman feishu read-through mode ([#412](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/412)) ([2f68b65](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2f68b65965094070e99ea72f16fbe0d11ec5d901))
* support Feishu-backed daily report auto-publish ([#410](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/410)) ([254afb7](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/254afb7f2cee1bf8c1dade66fc0723c4d7349b1a))

## [0.2.82](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.81...v0.2.82) (2026-08-09)


### Features

* add xiaoman weekly loop production timers ([#408](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/408)) ([8693f2b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8693f2b4446993b6986b5e803718f4a1b77d7f11))


### Bug Fixes

* enable xiaoman activity feishu read through mode ([#409](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/409)) ([b92e07b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b92e07b71299a5a048e63e8e54b53ed202151ed3))

## [0.2.81](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.80...v0.2.81) (2026-08-09)


### Features

* **deploy:** add production timer activation requests ([#404](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/404)) ([3bea0f3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3bea0f3037ffea52ede489bde5144cfd47966866))

## [0.2.80](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.79...v0.2.80) (2026-08-09)


### Bug Fixes

* add xiaoman activity read-through production config ([51148c7](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/51148c7cbf94de557376e5113b89fbf9aa6aba2a))

## [0.2.79](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.78...v0.2.79) (2026-08-09)


### Features

* **xiaoman:** add weekly preview production cutover ([#402](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/402)) ([8254fc5](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8254fc5fb34f51230067669f4d14693ba93eaae6))

## [0.2.78](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.77...v0.2.78) (2026-08-09)


### Bug Fixes

* **erhua:** add reviewed legacy cron retirement ([#399](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/399)) ([865231e](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/865231eb8621e3c15084ddb6ba816271348c94f2))

## [0.2.77](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.76...v0.2.77) (2026-08-09)


### Features

* **xiaoman:** add daily report production config apply ([#398](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/398)) ([bc66508](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/bc665085dbe4dec7238a8c75f496adce97f4d788))

## [0.2.76](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.75...v0.2.76) (2026-08-09)


### Bug Fixes

* make Erhua morning brief production activation self-contained ([#395](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/395)) ([c017e17](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c017e177895a84dcc1ea7c9edc4f489bc32e0ae6))

## [0.2.75](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.74...v0.2.75) (2026-08-09)


### Features

* **erhua:** activate morning brief production timer boundary ([#394](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/394)) ([7a53bce](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7a53bce690bb240faea5042a8d342a10785564c5))
* **erhua:** add morning brief no-publishable activity follow-up ([#392](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/392)) ([b1b9a79](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b1b9a798720c6005f982497dcb6872209c8edb92))
* **operations:** add Xiaoman daily report auto-publish ([b342000](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b342000ffc872907b3c23913ebbedab14584cfdc))
* **xiaoman:** activate weekly-preview workflow with cutover runbook ([9bb13a2](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9bb13a2511554bd11936aa4bdce6c5b482824748))
* **xiaoman:** add daily case-report workflow for 秦托邦的小伙伴（新） group ([#389](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/389)) ([5d65a51](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/5d65a51f348827770255912e85cce38e448014d5))
* **xiaoman:** add deterministic weekly_preview announcement mode ([#384](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/384)) ([3087a82](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3087a82ab887bd14309c38cf849063462e9036ef))
* **xiaoman:** add weekly minimum loop announcement modes ([#382](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/382)) ([4c5d858](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4c5d858651a4b67f48e82d304b690b84dd116f85))


### Bug Fixes

* harden QiWe activation env value parsing ([#381](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/381)) ([c1bbbaa](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c1bbbaad439c4d966a8d8c9ea62e8155e6d09766))
* trust release unit identity for QiWe config ([#379](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/379)) ([ff2568a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ff2568a7efcceb614e1a5d7049e20f2a53afaf30))


### Documentation

* document conversation-created Xiaoman timer storage ([#383](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/383)) ([15789e6](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/15789e69d590ba2f87ee994fd1a784d69a0d5fe8))
* **hermes:** add env-drift and secret-rotation review inventories ([#388](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/388)) ([dc743be](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/dc743bef43ada9b2aa4958880e1a4da2c685b47a))
* **hermes:** add erhua mention-guard review inventory (治二花抢答治理证据) ([#387](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/387)) ([67cba72](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/67cba720b71f643ca84e538478dab7b530679ebc))
* **hermes:** add xiaoman weekly-preview cron declaration review inventory ([#385](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/385)) ([b842aeb](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b842aeb0441d4123aad66ee4e2230af3cc1da8d5))
* **xiaoman:** keep preview timer design non-executable ([#391](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/391)) ([675e1a6](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/675e1a6c029f567cb2aacc9c7fe582ded01dd018))
* **xiaoman:** record daily report systemd design draft ([#390](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/390)) ([b844bc4](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b844bc44d1ff1d9f9efe1cf978c4d559ddf9dde2))

## [0.2.74](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.73...v0.2.74) (2026-08-04)


### Bug Fixes

* align QiWe send Feishu approval gate ([#377](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/377)) ([0999d7c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/0999d7c8358b29b23ff708dbaece465a85c42069))

## [0.2.73](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.72...v0.2.73) (2026-08-03)


### Bug Fixes

* add QiWe send production config gate ([14b8a2e](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/14b8a2ea6c0161deace53b4bf7be84343950d1b8))

## [0.2.72](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.71...v0.2.72) (2026-08-03)


### Bug Fixes

* redact Huabaosi canary reviewer evidence ([#373](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/373)) ([1e0ddb7](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1e0ddb73189ce6ef73c612df04b5cc4528f1e51e))

## [0.2.71](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.70...v0.2.71) (2026-08-03)


### Bug Fixes

* accept redacted Huabaosi canary previews ([#371](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/371)) ([62cdabf](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/62cdabfc61000c0efcf8b81618a791f98bba4b03))

## [0.2.70](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.69...v0.2.70) (2026-08-03)


### Bug Fixes

* normalize production sidecar env metadata ([#369](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/369)) ([4eec309](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4eec309a3b6e84de4f471e7890d9d84f299358ea))
* **xiaoman:** align rollover restart target order ([#368](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/368)) ([0354173](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/035417348ec2f153e38622627c5f23250393379d))

## [0.2.69](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.68...v0.2.69) (2026-08-03)


### Bug Fixes

* **xiaoman:** close shared database rollover gap ([#366](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/366)) ([2dc1431](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2dc1431d97b45ac9086fee0600d812a9fbe695dd))

## [0.2.68](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.67...v0.2.68) (2026-08-03)


### Bug Fixes

* **xiaoman:** accept squash-merged completion PR evidence ([#364](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/364)) ([4ee0bee](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4ee0bee366384f2ae91ab8a92387428c388e2e5d))

## [0.2.67](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.66...v0.2.67) (2026-08-03)


### Bug Fixes

* **xiaoman:** align release trust boundary ([#362](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/362)) ([255f25d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/255f25d996e8f3cba557bf8e2feb239e1c77e982))

## [0.2.66](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.65...v0.2.66) (2026-08-02)


### Bug Fixes

* **xiaoman:** audit third followup escalations ([#359](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/359)) ([ba6e720](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ba6e720718f2e3347732810c847808cae2d2ec94))
* **xiaoman:** close trusted poster production config ([#358](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/358)) ([985292f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/985292f4b484682dd88d3fe377b90fb338201cef))
* **xiaoman:** connect followup recaps downstream ([#356](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/356)) ([d4cb86b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d4cb86b98de246591a594d65f599837884fe0883))
* **xiaoman:** harden poster production closeout ([#360](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/360)) ([06cd1f0](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/06cd1f04813aa75cda392c379f47107b8b1ab357))


### Documentation

* **xiaoman:** clarify completion boundary ([#361](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/361)) ([f17710c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f17710c703b5b4db1180af9a2a78b80b8385fec7))

## [0.2.65](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.64...v0.2.65) (2026-08-02)


### Bug Fixes

* **xiaoman:** add public reply rewrite guardrail ([#351](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/351)) ([dd084c2](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/dd084c2f929bb33fd0182d1c0f1a8bff3820cc04))
* **xiaoman:** bind trusted Feishu message sessions ([#350](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/350)) ([3b4545d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3b4545dd642647c6029914a20b0e16d722557d8a))
* **xiaoman:** route material followups internally ([#355](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/355)) ([28db28b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/28db28b71961065023eb7a4ad1469863203aebd3))
* **xiaoman:** support explicit material followup attempts ([#354](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/354)) ([fadc0d9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/fadc0d9b7c9888630b60954d2c7a0819c1a23ac8))

## [0.2.64](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.63...v0.2.64) (2026-08-02)


### Bug Fixes

* **runtime:** preserve Erhua default model in provider overlay ([#348](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/348)) ([459020b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/459020b14a84afd73734fe36e3949dc0392e9162))

## [0.2.63](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.62...v0.2.63) (2026-08-02)


### Features

* **runtime:** add authenticated Xiaoman conversation ingress ([f1e0347](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f1e0347b0b983f628f42c8db65b9017c8f251c3c))
* **runtime:** add authenticated Xiaoman conversation ingress ([90eba66](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/90eba6646e678a6b89e378d2e0fc59d9051e644f))
* **runtime:** add scoped Xiaoman group poster delivery ([#347](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/347)) ([6d4c283](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6d4c283a58d0311250e6b103fd4ad55c4175c81e))
* **runtime:** add Xiaoman conversation poster participants ([#346](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/346)) ([05d648e](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/05d648ebb328b573ae7ef860c2520bf9c6119f1a))
* **xiaoman:** add material followup attempts ([561a64d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/561a64d8d69da8b9d0cf7aa54cd2fd48c3e787c2))
* **xiaoman:** add material followup scan worker ([8c6b0ab](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8c6b0abb8eba0e5b91bfea00a05d0ab3f4014e3f))


### Bug Fixes

* **runtime:** reject poster protocol downgrade after cutover ([b727b7d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b727b7da230ace8603b30121206286407ac747bb))
* **runtime:** require explicit Xiaoman ingress enablement ([c564695](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c564695e82a9fe87439fc9678020ee2e371c03d3))
* **xiaoman:** align material followup date and reports ([587d8e5](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/587d8e555c54f468725a482b0c828ee0880e11cc))
* **xiaoman:** harden material followup worker guards ([2407f35](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2407f353b0c835abc511ee5a1e9b8f6d1320c792))


### Maintenance

* merge master into xiaoman material followup worker ([bce61eb](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/bce61eb35bf3e81382fb198c86a7b0ad79bc7e59))

## [0.2.62](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.61...v0.2.62) (2026-07-31)


### Bug Fixes

* **runtime:** secure Xiaoman poster review callbacks ([#341](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/341)) ([c7aec35](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c7aec35346ef1177bfd90d403f9d64d7991c372c))

## [0.2.61](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.60...v0.2.61) (2026-07-31)


### Bug Fixes

* **deploy:** install Xiaoman poster units ([#339](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/339)) ([77dbcd9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/77dbcd9c594f67b3a74e7103e8de343a29713f95))

## [0.2.60](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.59...v0.2.60) (2026-07-31)


### Bug Fixes

* **deploy:** add guarded legacy runner bootstrap ([#336](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/336)) ([53e920f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/53e920fbe7341266739e761d4d2b772e9fb0923b))

## [0.2.59](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.58...v0.2.59) (2026-07-31)


### Features

* **runtime:** add async Xiaoman poster return ([#334](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/334)) ([de615a7](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/de615a75a5b868fedd12a882a7451b56404126c0))

## [0.2.58](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.57...v0.2.58) (2026-07-30)


### Bug Fixes

* **deploy:** route Xiaoman preflight to QiWe companion ([#332](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/332)) ([b9ca505](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b9ca505c182fcd87f9fda03b1c82e266ccc769a0))

## [0.2.57](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.56...v0.2.57) (2026-07-30)


### Bug Fixes

* **runtime:** align QiWe callback and evidence contracts ([#330](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/330)) ([dcaba2b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/dcaba2b744a55151f5146b373609f076e14d2067))

## [0.2.56](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.55...v0.2.56) (2026-07-29)


### Bug Fixes

* **runtime:** accept QiWe callbacks without filename ([#328](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/328)) ([8eba57b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8eba57b1b68026b45d771b7839e7062d40d7d80c))

## [0.2.55](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.54...v0.2.55) (2026-07-29)


### Bug Fixes

* **runtime:** classify QiWe temporary URL failures ([#326](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/326)) ([2001c9b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2001c9bbde5034b5f0e0248264c38fd0fc33bc47))

## [0.2.54](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.53...v0.2.54) (2026-07-29)


### Bug Fixes

* **runtime:** load Feishu primary-storage artifacts for QiWe ([#324](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/324)) ([e803b6e](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e803b6ed3afa569b1413a6de326e165e9a24024e))

## [0.2.53](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.52...v0.2.53) (2026-07-29)


### Bug Fixes

* **deploy:** bind QiWe Feishu release identity ([#322](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/322)) ([56b41de](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/56b41de091dc9391324e3c4e4e92507061f99462))

## [0.2.52](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.51...v0.2.52) (2026-07-29)


### Bug Fixes

* **runtime:** repair Xiaoman production delivery gates ([#320](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/320)) ([9f63af8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9f63af82e354c8cc8f587896b1476debfd682cc5))

## [0.2.51](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.50...v0.2.51) (2026-07-29)


### Bug Fixes

* **deploy:** bind release identity at exec boundary ([#318](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/318)) ([7272f51](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7272f51090430173d682c149bfa32fd0a9c98ceb))

## [0.2.50](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.49...v0.2.50) (2026-07-29)


### Bug Fixes

* **deploy:** pin runner helpers and quarantine bytecode ([#316](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/316)) ([1e9f7e1](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1e9f7e198b016660fe1096071b876b7ca8dc8971))

## [0.2.49](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.48...v0.2.49) (2026-07-29)


### Bug Fixes

* **deploy:** install qiwe companion runtime safely ([#314](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/314)) ([58fe291](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/58fe2919a6b5bfb387f2a90be2c04f9c4471339d))

## [0.2.48](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.47...v0.2.48) (2026-07-28)


### Bug Fixes

* **xiaoman:** pass reviewed target group id to send starter ([#312](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/312)) ([837c311](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/837c3113ba6c04e39bb93cdceabb2eb54878aae5))

## [0.2.47](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.46...v0.2.47) (2026-07-28)


### Bug Fixes

* **deploy:** allow reviewed same-sha runtime profile switch ([8f000e9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8f000e96e1c1cd9ba813e7f8baeaabcc96e36e9b))
* **deploy:** allow reviewed same-sha runtime profile switch ([4f05421](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4f0542141b6490cccea459a778044294659350b4))

## [0.2.46](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.45...v0.2.46) (2026-07-28)


### Bug Fixes

* **qiwe:** compile Feishu bridge in production artifact ([#308](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/308)) ([6c34220](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6c34220f7963ff29cdd009b04ab290842d454db3))

## [0.2.45](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.44...v0.2.45) (2026-07-28)


### Bug Fixes

* **qiwe:** expose sanitized upload failure stages ([649dd1f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/649dd1fc01e83f6550b8f1be0ed9ef37e5de0270))
* **qiwe:** expose sanitized upload failure stages ([0b0b214](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/0b0b2141c067b570121030a217f72a615cf4d34a))
* **qiwe:** preserve ambiguity after bridge write ([3598fd8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3598fd850dc25272a7e19093f34f0c2de0f1ec8f))

## [0.2.44](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.43...v0.2.44) (2026-07-28)


### Features

* **deploy:** distribute staging artifacts via COS ([#304](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/304)) ([3f8b7fc](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3f8b7fcf17be5d3f71b209bf3eea71810b1c179a))

## [0.2.43](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.42...v0.2.43) (2026-07-27)


### Bug Fixes

* **deploy:** accept combined staging env in qiwe smoke ([55386b1](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/55386b1fd55b9598efc0e9e99f16562b965c0b32))
* **deploy:** accept combined staging env in qiwe smoke ([ab1c0a6](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ab1c0a6b6d34ac4f67071a89039e9bc07a805472))

## [0.2.42](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.41...v0.2.42) (2026-07-27)


### Bug Fixes

* **feishu:** accept rich text fields during revalidation ([#300](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/300)) ([33a4862](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/33a48625465cb121738d7dce63358743de9de5fd))

## [0.2.41](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.40...v0.2.41) (2026-07-27)


### Bug Fixes

* **deploy:** bound staging download attempts ([#298](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/298)) ([4e7f342](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4e7f342d69b2dd676dcecfc9a639bd0d46ebab9a))

## [0.2.40](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.39...v0.2.40) (2026-07-27)


### Bug Fixes

* **deploy:** resume staging artifact downloads ([#296](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/296)) ([77411a9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/77411a9e50f3d0affad93a9632e452416ed7db2f))

## [0.2.39](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.38...v0.2.39) (2026-07-27)


### Bug Fixes

* **sidecar:** return fields for Feishu image revalidation ([b8dbd96](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b8dbd96547e08b3c5682117b4079c566fd3edd22))

## [0.2.38](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.37...v0.2.38) (2026-07-27)


### Bug Fixes

* **ci:** publish release required statuses ([4737485](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/473748568d0e08810985ca617c98d9916be53f7a))
* **ci:** publish release required statuses ([5074248](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/507424827869e03e220cdabc66bedc4c48fbfd20))
* **sidecar:** retain Feishu storage failure stage ([#291](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/291)) ([7823441](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/78234419d6cc4c3d86b5a204a463370b5685787e))

## [0.2.37](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.36...v0.2.37) (2026-07-27)


### Bug Fixes

* **sidecar:** allow reviewed staging database hash ([#289](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/289)) ([383fced](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/383fced4691e33817c6a21b685d9d48b9ce91a1a))

## [0.2.36](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.35...v0.2.36) (2026-07-27)


### Bug Fixes

* **xiaoman:** map activity plan fields ([#287](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/287)) ([9259b1a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9259b1af46b57cacc8e465cd8aa9a74c191b3186))

## [0.2.35](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.34...v0.2.35) (2026-07-26)


### Features

* **xiaoman:** add promotion details mutation ([a73d9ca](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a73d9ca1e01f157a23942bc3753dd91b1da2318f))

## [0.2.34](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.33...v0.2.34) (2026-07-26)


### Bug Fixes

* align huabaosi image evidence contract ([#284](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/284)) ([077ba8b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/077ba8bdccee9cdf5958de92b98900355843fc0a))
* **deploy:** provide local evidence chain database fixture ([#281](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/281)) ([95b3a38](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/95b3a38c6a57442977ada1dee79e2a1169ec3941))
* **deploy:** validate evidence PR body on master ([#283](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/283)) ([415dabb](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/415dabb5529d3a990808a0b1eb6904a1b63d43c4))

## [0.2.33](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.32...v0.2.33) (2026-07-26)


### Bug Fixes

* **huabaosi:** avoid writing Feishu readonly update time ([#279](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/279)) ([ea412e5](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ea412e53459b28e4ffeac9acf236470ce76a1ef2))

## [0.2.32](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.31...v0.2.32) (2026-07-26)


### Bug Fixes

* **deploy:** keep xiaoman evidence smokes bash compatible ([#278](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/278)) ([80d08ad](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/80d08ad755a9d8ec5aa6e6bfe8b06fc6dd51189c))
* **sidecar:** compile qiwe-production adapter error boundary ([8e2744d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8e2744dc1e9f4531c83f341642fcd2053e80eb6e))
* **sidecar:** compile qiwe-production adapter error boundary ([2e23fd9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2e23fd92a49739890ecc544bc9db7f994784ea5b))
* **sidecar:** compile qiwe-production adapter error boundary ([#276](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/276)) ([8e2744d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8e2744dc1e9f4531c83f341642fcd2053e80eb6e))

## [0.2.31](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.30...v0.2.31) (2026-07-25)


### Bug Fixes

* **deploy:** adopt same-sha runtime profile ([#274](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/274)) ([18dbc03](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/18dbc037be8638603039de56615d00dfd929d535))

## [0.2.30](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.29...v0.2.30) (2026-07-25)


### Features

* **deploy:** harden xiaoman production evidence handoff ([#272](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/272)) ([103d7ad](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/103d7ad2493c797ca011d01946feef22bebecdee))

## [0.2.29](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.28...v0.2.29) (2026-07-23)


### Bug Fixes

* **deploy:** isolate WeCom observation journal window ([#270](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/270)) ([b006ded](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b006dedf8d313333a6b8d4ea008b0ec9645b3e5c))

## [0.2.28](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.27...v0.2.28) (2026-07-23)


### Bug Fixes

* **deploy:** align production observation boundaries ([#268](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/268)) ([5fa3b56](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/5fa3b56e616db54340ce1986c2ee7264470e9a7f))

## [0.2.27](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.26...v0.2.27) (2026-07-23)


### Bug Fixes

* **deploy:** preserve Huabaosi observation config ([#266](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/266)) ([d7bd4ac](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d7bd4acb41201f43ceab618a0170a078a4a0e19e))

## [0.2.26](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.25...v0.2.26) (2026-07-23)


### Bug Fixes

* **deploy:** bind Huabaosi services to release SHA ([#264](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/264)) ([56f82ec](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/56f82ec494fb40a4e245c0fff49a75f5a2ba0797))

## [0.2.25](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.24...v0.2.25) (2026-07-23)


### Bug Fixes

* **ci:** enforce full Release Please validation ([335e9ad](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/335e9ada48682bcf5c1e372c284ca418041409cc))
* **ci:** validate Release PR-Agent required check ([cafc9c9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/cafc9c9d5f1dd38b3bc051ade5d5faa4730e5e92))
* **runtime:** allow bounded uv python home alias ([d79f452](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d79f452284edbd251d84e4034239f4b157d1dda6))

## [0.2.24](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.23...v0.2.24) (2026-07-23)


### Bug Fixes

* exclude qiwe feature from huabaosi production artifact ([#258](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/258)) ([87cf0d8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/87cf0d877189c83ad3629b5dcae090674acf46c9))

## [0.2.23](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.22...v0.2.23) (2026-07-22)


### Bug Fixes

* bind huabaosi observation to release sidecar ([#257](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/257)) ([c19f62d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c19f62db5b5bc76031d1987c46bff127253fde21))
* harden huabaosi canary test boundary ([#254](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/254)) ([ef44d6a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ef44d6a7f3bc5fc41399437ee2c61753b3cd6a26))
* surface deploy runner failure stage ([#256](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/256)) ([1b4abf6](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1b4abf6c65e4464c18ff8c97838296d5834dc006))

## [0.2.22](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.21...v0.2.22) (2026-07-22)


### Bug Fixes

* guard qiwe callback bridge production activation ([#251](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/251)) ([89614e3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/89614e3f24b1d632bb8b122fe2744630bc17ff86))
* isolate xiaoman production preflight child env ([#252](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/252)) ([93a37b5](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/93a37b5746543dbcee70568a2931620e22bddb71))
* pin huabaosi production activation systemctl ([#253](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/253)) ([916a237](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/916a2371a1d819ae162ab06cadc0540da8273563))


### CI / Deployment

* tier heavy pull request checks ([#249](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/249)) ([3d7f0d4](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3d7f0d4091eeefcf91500e3f4788ae05dbe9ba7d))

## [0.2.21](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.20...v0.2.21) (2026-07-22)


### Features

* build xiaoman completion manifest ([#247](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/247)) ([294f36d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/294f36d483e92bfd8544f08504d8b585ce394339))


### Bug Fixes

* align xiaoman qiwe production boundaries ([#244](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/244)) ([03c7767](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/03c7767cd209cc5b82ae987919145be647f1db23))
* **runtime:** allow standard Hermes venv Python entry ([#248](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/248)) ([4f4b4b3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4f4b4b31aac08946c3339446665be52ed83462d2))

## [0.2.20](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.19...v0.2.20) (2026-07-21)


### Bug Fixes

* align image dimensions and timeouts for gpt-image-2 provider ([71564ec](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/71564eca91f2af8b984438715bae4b5467311a85))
* declare text_group_message_request_prepare in xiaoman plugin manifest ([f22d8e1](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f22d8e1cfe312fbe848898da0bbfff41810fbe7c))
* match image dimensions to gpt-image-2 provider output (1254x1254) ([bbd40af](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/bbd40af10c11ce9a21f041cb1c9fdecfa49c48a7))
* revert SPECIFICATION string, keep dimension fix for 1254x1254 ([55c5f32](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/55c5f32afe8c908e633f37b6c0ebce95e8d117b0))
* **runtime:** govern Erhua Livecool provider activation ([#243](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/243)) ([0e431d0](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/0e431d0fe6fa8615e9b76f655872bccae0163efd))

## [0.2.19](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.18...v0.2.19) (2026-07-21)


### Features

* add qiwe image send production activation ([#220](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/220)) ([8cd47bd](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8cd47bda6f8f0cf885f381b1524ce17978522308))
* add qiwe production callback bridge ([#223](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/223)) ([0918b40](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/0918b408bd3a4dd534f182a3db4f2dd1813406c3))
* add xiaoman legacy cron observation ([#224](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/224)) ([463414f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/463414f30cb85563f1495e433f50c059d9565873))
* add xiaoman material follow-up drafts ([#225](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/225)) ([f3574c3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f3574c3ffd40d0636fb709729d89074d0c83b6b7))
* check huabaosi production canary evidence ([#227](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/227)) ([98e4f85](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/98e4f85e55615dbca0d87f20c78f6d8e99bcd67c))
* check qiwe group arrival evidence ([#230](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/230)) ([a039cdc](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a039cdc07c08689e5342cc0c112c392886ce4774))
* extend xiaoman recap starter path ([#239](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/239)) ([d7b4e65](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d7b4e6561b5f6cac72f56d61ff14afbe8255bc63))
* prepare xiaoman text group message requests ([#235](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/235)) ([713d9bf](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/713d9bf85f6439eda5cf0c66840967a902d31eb8))


### Bug Fixes

* bind qiwe activation database hash ([#229](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/229)) ([4518bda](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4518bda4bdb73cfd387a64bff210d67a847bf8b2))
* bind xiaoman completion evidence to release ([#238](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/238)) ([fe2a69b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/fe2a69b1c517648feebdacc55c6e94dd9cb863a6))
* bind xiaoman evidence route phases ([#226](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/226)) ([7bfa2ec](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7bfa2ece53e579172a82e05725b5a1ffcae7d3e8))
* bind xiaoman send-ready evidence chain ([#232](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/232)) ([4625160](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/462516072eacb6c7fbc97101650af4b92695dfe0))
* exclude production-ready from xiaoman completion claim detection ([#241](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/241)) ([#241](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/241)) ([ce1891b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ce1891b4ed1b2b21050c19ad55feed0c5ffad0f3))
* require huabaosi canary completion evidence ([#228](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/228)) ([eb64a74](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/eb64a747bf4deaf4c25f595a5289f6894992edf5))
* require qiwe arrival completion evidence ([#233](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/233)) ([43dc09f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/43dc09f91852cedf714cae9c2f112407a19854d4))
* retain huabaosi canary release boundary evidence ([#237](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/237)) ([cac58ee](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/cac58eee10cf0653a8c02253903989d28d43cc34))
* treat guard/protect/prevent as negation in xiaoman claim detection ([#242](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/242)) ([5275bb1](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/5275bb1942773267cfb9b7728106485ca7785378))


### CI / Deployment

* guard xiaoman production-complete release claims ([#231](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/231)) ([528d561](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/528d561ee6508b4d36a41afce41731d2a8e16aab))
* require qiwe arrival release evidence ([#234](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/234)) ([462f149](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/462f149bf39c718aaea9177a35fb4c07e13279c9))


### Documentation

* guard xiaoman text mvp completion boundary ([#236](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/236)) ([2c76b5b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2c76b5ba60e61aa7eccd601984da012d7c816f53))
* mark xiaoman AgentOS-only path as production-ready MVP ([#240](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/240)) ([98f3ea3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/98f3ea3950bd6fbc0d455a76ce88c4fd84f777c7))

## [0.2.18](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.17...v0.2.18) (2026-07-20)


### Features

* add xiaoman promotion review draft ([#221](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/221)) ([d77448c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d77448c680f4d3309d640d763fab18581d804530))
* add xiaoman text announcement mvp ([#218](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/218)) ([4f120c3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4f120c379ea61cc36012ac6ddce184f6efcf997b))


### Bug Fixes

* align huabaosi canary env ownership ([#219](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/219)) ([e948d87](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e948d874f7040293329f35a9b4532adcd1d15bee))
* harden xiaoman evidence record parsing ([#216](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/216)) ([822eed1](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/822eed17068a16e8e2cb14f6abae9482e4b0854f))

## [0.2.17](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.16...v0.2.17) (2026-07-20)


### Features

* add xiaoman production completion evidence gate ([#215](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/215)) ([1e40644](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1e4064497f1834fd4cd3779a1681229ba41f036e))
* add xiaoman production evidence gate ([#214](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/214)) ([ae8415f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ae8415f2cfde53c74526077613ae1b53fe94494c))
* **deploy:** add one-shot production image canary ([#211](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/211)) ([c8d2003](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c8d20031337a8c077e6e923685a975eedddab8e4))
* enable qiwe image-send production observation ([#212](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/212)) ([3b0c11d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3b0c11dfc91600be45f88aac3297b9a168222ea6))


### Bug Fixes

* normalize production release staging modes ([#209](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/209)) ([5ccfed1](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/5ccfed1938f9d8aaab2a2b3961c5e7b1dee7fae6))
* package staging smoke runners ([#210](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/210)) ([40a713c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/40a713ca7c652161627163d150ceba66769ddff5))
* repair same-sha release metadata ([#206](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/206)) ([b775670](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b775670f770e3fbbc64ab5f3a185bbf31e665799))
* require disabled Huabaosi canary timer ([#213](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/213)) ([1586654](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/158665416950b00b51b2f011eb82177c38d6ca8a))
* validate existing production releases ([#207](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/207)) ([3a1dafd](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3a1dafd231d828d04a8f52f44e8ab08f76ea5632))

## [0.2.16](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.15...v0.2.16) (2026-07-19)


### Bug Fixes

* extend aliang image provider timeout ([#204](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/204)) ([6e2d349](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6e2d349ac0d6cb2deef219fed9d3c41e7befd28d))
* make staging provision modes deterministic ([#202](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/202)) ([1e918d3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1e918d3f5a25f4739ca44f9c9992517243261b01))
* normalize production release archive owners ([#203](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/203)) ([e517d6f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e517d6f1622400399c44e4c4f818d3b723724ba8))
* normalize production release metadata modes ([#200](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/200)) ([54df434](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/54df4347cc7a7c643f8033427385985e8fa575b2))
* preserve image generation audit outcome ([#205](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/205)) ([d404a21](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d404a21e6dd2c4ae63184477da6ff75eeb87bd54))

## [0.2.15](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.14...v0.2.15) (2026-07-18)


### Features

* approve revalidated feishu images ([ab2ed2a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ab2ed2a8170ec1c7a747b9114ae8c3f1e0efa8c0))
* bridge feishu images to qiwe staging ([3493318](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3493318e6e60c0d0878be1fe8e865095cd71baf0))


### Bug Fixes

* add feishu primary storage revalidation ([#186](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/186)) ([e415c2d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e415c2d5feff7ff98e74d4729d8cf34598b0e132))
* add staging values observation gate ([#181](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/181)) ([caeddc3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/caeddc385eae51b15a04f14413ca060a8b8f40b9))
* bind staging image evidence to sidecar hash ([#199](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/199)) ([239a4d2](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/239a4d2caceffffb9adaba59acd6e53b9a1447db))
* compile staging feishu primary storage ([#185](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/185)) ([7b0adc8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7b0adc8f4ec8ba32e6f4398b90762c592eb5d847))
* harden user-facing failure handling ([3c07c31](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3c07c31e7c9fd2d67c7156ecb2f543a703511a8f))
* package release acceptance docs ([027ee63](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/027ee6360f97b7d9c7127389f4058b42070d4d5f))
* prevent stale staging artifact provisioning ([10b8820](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/10b8820b412497bf66bb79a069ef854f9af7ddf1))
* tighten staging host allowlists ([#198](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/198)) ([81fddf9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/81fddf9c854c4191ffbdd3734d2cdee64589ba91))
* tighten xiaoman staging evidence gate ([1d02be4](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1d02be4c70068c112129c291cc2e68bbdb1ab160))


### CI / Deployment

* run staging evidence contract tests ([#182](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/182)) ([a53e3b2](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a53e3b2f07ab844ae67f854c7f299b90ed9241a2))


### Documentation

* align feishu qiwe staging state ([6b7204d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6b7204d3814a3e038995d15e5bb91b4b2d82623e))
* align staging release acceptance checks ([42ca0a4](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/42ca0a4d95426b37cc55a118330c34dd30aee208))
* clarify qiwe staging media allowlists ([d8990f7](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d8990f7252bff99095f817ea74fa6bdbb22dc631))
* make release evidence head-aware ([7b11b1a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7b11b1a420c12586339bc28feeec132dd594b5f9))
* record feishu qiwe delivery boundary ([#183](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/183)) ([1706c56](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1706c56cde5cc3e139bada9c64bbe294249dda8b))
* record v0215 release decision evidence ([#184](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/184)) ([51ab4b1](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/51ab4b116a78731652b0c87afd60b15af8629197))
* refresh v0215 release evidence ([bb5b920](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/bb5b9201f6a49f1e89d1e26412c84938fc47c618))
* refresh xiaoman completion gate release state ([6e7c347](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6e7c347c1e9f9447f0de38260de673bb39e814db))

## [0.2.14](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.13...v0.2.14) (2026-07-17)


### Bug Fixes

* **erhua:** ship forecast-first weather broadcast ([#175](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/175)) ([8a9352d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8a9352d3c7d18eaffca0078a092b818714439fe9))
* include staging env renderer in deploy bundle ([afed324](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/afed3240d19b501336bca84f8bba267cc6ddca41))


### Documentation

* add release acceptance guardrails ([#178](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/178)) ([2c50f02](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2c50f027961dca4993e0a19d95f678512b237ccd))
* add staging runtime values template ([#176](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/176)) ([764c8d7](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/764c8d7b6c26a1289aa624ce478501969232e25b))
* record xiaoman production completion audit ([d850601](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d85060107fb96fd12a465d240f10dd5dba4d9868))

## [0.2.13](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.12...v0.2.13) (2026-07-17)


### Features

* add staging runtime env renderer ([#171](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/171)) ([f1ff1cc](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f1ff1cc983c1f4062b206f38de06a29d1cfc14b5))
* add xiaoman activity phase update tool ([#168](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/168)) ([514e6d9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/514e6d9c5886389d67509b08092e8feced504086))


### Bug Fixes

* align Huabaosi staging storage with Feishu Base ([#172](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/172)) ([cc4fe19](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/cc4fe193e4758ba1082caa7562bc4c1889569b77))


### Documentation

* clarify xiaoman recovery artifact follow-up ([#169](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/169)) ([867acee](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/867aceeb2c97c9bc3fd7c56a6095633ba3b7a1ac))
* record staging runtime env blocker ([#170](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/170)) ([0b64ab5](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/0b64ab589d47910c2ec9ce3fa8013456cc7ee850))
* record xiaoman read-through recovery ([#166](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/166)) ([c21cbc5](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c21cbc551ee2fab98197f910583d8a7b730eef51))

## [0.2.12](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.11...v0.2.12) (2026-07-17)


### Features

* add staging runtime readiness evidence ([#165](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/165)) ([a32604f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a32604f65ebda977c2d8118d34f69b358ec41a60))
* add staging sidecar artifact builder ([#159](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/159)) ([c969b0d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c969b0d1e2f4b635f681e57d6d4d16880b391f76))
* add staging sidecar provisioner ([#160](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/160)) ([37fff8b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/37fff8bf819f0df68825961203e7998b51a07c31))
* add xiaoman activity phase routing ([#153](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/153)) ([86b5a40](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/86b5a40a6746903263213991c5e2ef0c917d8107))
* enable huabaosi feishu mirror production ([#152](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/152)) ([8064c1b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8064c1b65e1d8e684ce9b5fe7399f9a32134562f))
* enable Huabaosi Feishu mirror production activation ([#158](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/158)) ([18042a4](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/18042a4d16b0dd75c112a2692ac1fa5caea8406c))
* store Huabaosi canary images in Feishu ([#154](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/154)) ([b810c20](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b810c20be38ba9f252482ee01923a267c89d9394))


### Bug Fixes

* harden Huabaosi staging smoke env parsing ([#156](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/156)) ([3f05237](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3f05237a03f78e177b19fe036b51e38dd6f8181c))
* xiaoman activity read-through records ([#163](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/163)) ([9e4bb54](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9e4bb54187cd23f1209143e7275775cf7cba3102))


### Documentation

* add QiWe staging send runbook ([#155](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/155)) ([b6d3695](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b6d3695364cb0919d3bfedcbd706952f1a1319f3))
* clarify Huabaosi Feishu production storage config ([#161](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/161)) ([960d3fb](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/960d3fbf0e2d298685a74136256f71f5d7c4ccf2))
* clarify shared staging env handling ([#157](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/157)) ([c8231d2](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c8231d2be3f07e879c39904c59a773b6bc3b8b21))
* record qiwe isolated staging verification ([#150](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/150)) ([ffd1885](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ffd18850e5203ec8036fb2c4319ce2518ce7da45))
* update staging runtime artifact evidence ([#162](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/162)) ([0134d02](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/0134d02d1c38a2fc0367b49426f64955623bff8c))

## [0.2.11](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.10...v0.2.11) (2026-07-15)


### Features

* add guarded huabaosi feishu artifact mirror ([#149](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/149)) ([12b1e10](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/12b1e109b0820bd460f092ab00f9010dc4ebc6ee))


### Bug Fixes

* align xiaoman activity mutation wrapper ([#146](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/146)) ([7e40f24](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7e40f246f5b363cc060df7a3fde6c8569ba73d38))
* tighten production readiness blockers ([#145](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/145)) ([23c4317](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/23c431708fb33f93b9e4b09aeb5b77f11d5ae040))


### Documentation

* record v0.2.10 follow-up deploy evidence ([#148](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/148)) ([aef01c0](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/aef01c023ba1073d3b68e25d8131496ffb71a0ba))

## [0.2.10](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.9...v0.2.10) (2026-07-15)


### Features

* add qiwe image send staging smoke ([#137](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/137)) ([11f8bae](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/11f8bae757b45a50b46722fc35971e76a436424a))
* add xiaoman profile bundle observation ([#140](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/140)) ([872a860](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/872a860f1165eedbb191b67cbcac6810b6104e64))
* add xiaoman profile values migration ([#141](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/141)) ([aaafa5e](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/aaafa5e3b0cb3cd750dc98ba91b628890ccab859))
* add xiaoman qiwe callback staging bridge ([#139](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/139)) ([be0239a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/be0239ab5c54511057898ecfb47c0bfd14ca2ef1))
* enable aliang production image generation ([#143](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/143)) ([269b93e](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/269b93ead7caea331ea61f5444bf9687f8d44860))


### Bug Fixes

* align huabaosi observation with release runtime ([#134](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/134)) ([1733067](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1733067823fa9002783a9a0eb4a55afa8cdc5963))
* terminalize stale image generation claims ([#135](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/135)) ([293d61a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/293d61a8479cb09f077ad9d115a04efb8f1512e3))


### Documentation

* align aliang production feature guardrail ([#144](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/144)) ([0f45f96](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/0f45f96b433db684207861d6ccb5def1913ed145))
* record xiaoman production path baseline ([#138](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/138)) ([5e12738](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/5e12738ea67793c4402fb32ab3a2d7b0ffd71348))


### Maintenance

* extract Hermes WeCom server patch ([#142](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/142)) ([a1894d1](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a1894d1bebe04af33cf31ad7d792678700f2e2ac))

## [0.2.9](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.8...v0.2.9) (2026-07-14)


### Features

* add qiwe callback shape evidence ([#130](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/130)) ([02ac008](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/02ac008b2b550b2aef5f50e4bf17323619a0db39))


### Bug Fixes

* compile-gate huabaosi live adapter ([#124](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/124)) ([f466d72](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f466d72e688454f227b540c7fd56857ef90e4533))
* release group send-ready claims ([#131](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/131)) ([b47d66b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b47d66bdc3bb93af105553ea61fbe34569957373))


### CI / Deployment

* execute staging adapter tests ([#127](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/127)) ([f5828bc](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f5828bc248e11d7012e7d0cb0c604caa3be411b8))


### Documentation

* record v0.2.8 release tag drift ([#133](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/133)) ([a8e2051](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a8e2051404c3e6bf1ba58cedcf281f6a32c81bbf))

## [0.2.8](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.7...v0.2.8) (2026-07-14)


### Features

* add guarded qiwe image send worker ([#119](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/119)) ([df764ad](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/df764ade57d4d81d00ab50fcaecfb5d3dc358401))
* add huabaosi wecom canary gateway ([#129](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/129)) ([b24f3e2](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b24f3e22b3f18e56c3b7b0a04ccb41da8d79b890))
* add huabaosi wecom observation smoke ([#123](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/123)) ([2a0bad9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2a0bad912b395dbde2c9fd3819fda8ee7d39cee4))
* add huabaosi wecom policy preview ([#128](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/128)) ([b59582f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b59582f47bea4559cf22368a74cacd47b8d03bc6))
* add huabaosi wecom shadow capture ([#126](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/126)) ([af8a71e](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/af8a71ed8724a924472104fd1df770b6cb706e8e))
* add qiwe image send state machine ([#116](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/116)) ([f4e83f8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f4e83f89afc8c250d0d45b89c3e0f5c8b4133ecd))


### Bug Fixes

* harden qiwe image send boundaries ([#122](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/122)) ([4092ed3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4092ed30973e30d21397cfb2292008ba44a7e3d9))
* stabilize xiaoman production preflight ([#118](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/118)) ([b3da53c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b3da53c369bd35303d87b61b3a8aed7cb99a85a7))


### Documentation

* align qiwe adapter status ([#121](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/121)) ([d9f500f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d9f500fb39335743eb24ae6ff9d76da5f9ea5fb0))
* define huabaosi wecom migration plan ([#120](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/120)) ([89d3795](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/89d3795d335a26f041db72cebfd714f59edad97f))

## [0.2.7](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.6...v0.2.7) (2026-07-14)


### Features

* add aliang image generation request boundary ([#93](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/93)) ([327f0f4](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/327f0f4727b207619eea88b9adf6680813d1e38a))
* add aliang image provider adapter ([#95](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/95)) ([b069ab5](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b069ab55055caad6611727dee9511ff894864c67))
* add aliang image staging preflight ([#98](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/98)) ([c549daf](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c549daff798780f12b15defea2684fe8fbdbe96e))
* add aliang image staging smoke ([#99](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/99)) ([a730451](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a730451cd9f2c4b5dc5c1da237ccc53c37be994e))
* add audited xiaoman event signal updates ([#103](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/103)) ([2ade858](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2ade858e4145abe9e027da3e8767faf87b607f8f))
* add qiwe image send contract ([#111](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/111)) ([6651c8d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6651c8d61d64011133f8dba3f40e0f176975f78a))
* add staging preflight diagnostics ([#114](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/114)) ([bce59c8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/bce59c854b30e4ad254b63ec26dbc499bcb70a12))
* gate aliang visual briefs on evidence ([#91](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/91)) ([1adda2e](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1adda2e6c617170fd804b3bfb9dcdce6cb8f238a))
* mirror recursive workflow status ([#108](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/108)) ([a7a97ba](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a7a97ba80f18c6ef2637329d56e4524e93f8fed2))
* produce reviewed jpeg image artifacts ([#112](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/112)) ([0d6ec34](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/0d6ec3481b780857ec0c73ea3fe703a7fad8dc3f))
* report recursive workflow status ([#107](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/107)) ([8cb8382](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/8cb83826fd75fab4bfe0ce48dd82e85f8bae89f7))
* retrieve xiaoman evidence from postgres ([#102](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/102)) ([42de966](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/42de966fb25cf564e5da5a2e49fb71055d40cd99))
* schedule xiaoman image request starter ([#100](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/100)) ([3f106bf](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/3f106bfbec3388d3b8e3fe5e1e2103c6a200f01c))


### Bug Fixes

* bound aliang image provider retries ([#104](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/104)) ([2a3af6b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/2a3af6b47d5656d3efa368081b8fdf71c22346e6))
* protect aliang image adapter claims ([#96](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/96)) ([dac3854](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/dac3854d1d64db9e86901c50ebf682169c398be9))
* redact qiwe callback credentials before capture ([#115](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/115)) ([6bffd73](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6bffd73f3f60086ef0af2a3a6c1fd255775f90db))
* remove deploy template secrets ([#97](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/97)) ([1d23f5f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/1d23f5fe9a0c75eca3aa8b90842d1c00ddd73411))
* report current qiwe jpeg boundary ([#113](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/113)) ([6427f46](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6427f46d546ded8d1fa44ce028ea92a259604a9e))
* validate generated image approvals ([#109](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/109)) ([7de7cb8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7de7cb85345c6821db7b61095fe753b0fad29372))


### CI / Deployment

* publish release validation status ([#106](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/106)) ([6c1bbf4](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6c1bbf4bb51adb57ef04ed56564484805c912d70))
* validate bot release pull requests manually ([#105](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/105)) ([c7e3a5b](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c7e3a5b97d78f62ec3e054cebb60a91018c90f10))


### Documentation

* align workflow architecture records ([#94](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/94)) ([4e3dca5](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4e3dca5ce51cb20f8a6a6034ef1d7ba9e701217e))
* define aliang image generation boundary ([#92](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/92)) ([b451673](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b451673b74557c92860c7f24a876ff0da8dd2ceb))
* record xiaoman v0.2.6 preflight ([#89](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/89)) ([265e828](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/265e828257d4e23f3187f2bdd32d821547793676))

## [0.2.6](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.5...v0.2.6) (2026-07-13)


### Bug Fixes

* report downstream worker dry-run state ([#86](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/86)) ([485f975](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/485f9750ac591998a49e61803e691c9f87dc185a))

## [0.2.5](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.4...v0.2.5) (2026-07-12)


### Bug Fixes

* install release systemd units ([#84](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/84)) ([db88d1a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/db88d1ae7215ec9f782059d5c1222870292d367b))

## [0.2.4](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.3...v0.2.4) (2026-07-12)


### Bug Fixes

* align rollback candidate with verified assets ([#80](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/80)) ([0cf86d0](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/0cf86d0c1b286597155b480a2aec8095cdbd44a8))


### CI / Deployment

* add xiaoman quality baselines ([#78](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/78)) ([20342c7](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/20342c758c33a88a03825ec2b26d3415f5d1ec1e))

## [0.2.3](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.2...v0.2.3) (2026-07-12)


### Features

* add xiaoman activity promotion starter worker ([#56](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/56)) ([338dd87](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/338dd870c1e66f7ca2d13bbc953af31523a736b6))
* add xiaoman activity send request starter ([#66](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/66)) ([af2924f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/af2924fc8995df1831d8e86b1f4c76d078ec3cc9))
* add xiaoman activity signal replay ([#42](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/42)) ([6955d41](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6955d41c1bcb78068cbc83cca76c4d1a10777929))
* add xiaoman activity signal worker ([#51](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/51)) ([e1da5bb](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e1da5bbcaf5b93ad768e037d6c6197a2ead6a9d8))
* schedule operations downstream workers ([#61](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/61)) ([db0e3b3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/db0e3b32ed8a0fda050054a8c54cc9cd0a26f430))
* schedule xiaoman activity promotion starter ([#57](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/57)) ([14fced8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/14fced80be709cfa4220fa4331e26da91ff22392))
* schedule xiaoman activity signal worker ([#54](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/54)) ([48bbbb6](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/48bbbb67babaccd040bd7848d2555da98e8872b2))
* schedule xiaoman send request starter ([#67](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/67)) ([34be23f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/34be23fee9068d0f09db666bca62c9f7a6ec2a6d))


### Bug Fixes

* align rollback policy for v0.2.2 history correction ([e4e47b8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/e4e47b8550303dc63e05521462d75188a6487260))
* **qintopia-weather:** add local-day weather periods ([#76](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/76)) ([d90efb3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/d90efb375e5324ee5c8bb45137afe8a67b23f243))
* reset release line to published version ([#58](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/58)) ([32cc69f](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/32cc69f57e078b83332b944f5f260083c591590b))
* resolve deploy restarts from live release base ([#39](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/39)) ([cbb30cd](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/cbb30cd8aa614ec0a4b0a16b3dc22dbf5c697625))


### CI / Deployment

* add selectable production rollback workflow ([#41](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/41)) ([aab600a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/aab600a1c77a1dbd5d5ff22d869b061c0fdb7ac4))


### Documentation

* add all contributors metadata ([#46](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/46)) ([c461767](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/c4617674aeb19ba4992910b47009b5d52216a496))
* add xiaoman production preflight record ([#72](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/72)) ([a289869](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a2898698620b8e6fbd77bef047656c0fb3d67930))
* list codeowners as contributors ([#48](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/48)) ([24136a1](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/24136a1a1b6b8d8ae0f17daae04fee66c44d1fb9))
* mark xiaoman preflight workflow active ([#74](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/74)) ([0e8b450](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/0e8b450506be70bb70a9681257b6496b6545277a))
* polish xiaoman production preflight status ([#70](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/70)) ([ca6e824](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ca6e824c878551ef0daf2ebc23c09567b91bf7e1))
* sync current Agent OS documentation ([#43](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/43)) ([a648754](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a6487548621b2a7138a0dc3f4238f7582f01ccbc))
* update xiaoman downstream timer status ([#64](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/64)) ([fba14e4](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/fba14e40588f5e1e047e09a3483ef1f98b650745))


### Maintenance

* add pre-commit quick checks ([#53](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/53)) ([9c29ad3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9c29ad3bfeb5c185629711ef0662f1c0a578658b))
* **master:** release 0.3.0 ([#40](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/40)) ([b8333d9](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/b8333d9953a7793669c25702b14c8a90d471d0bb))
* **master:** release 0.3.1 ([#47](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/47)) ([29b04ee](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/29b04ee620de427362cffe5e99287fcfbd3e8ade))

## [0.2.2](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.1...v0.2.2) (2026-07-08)


### Documentation

* update readme ([a82d4d3](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a82d4d352196ef8262484eff6e1709486e67a417))
* update readme ([#38](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/38)) ([dbd418d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/dbd418d027443027e5e862d2bd7375cf5adf8c18))

## [0.2.1](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.2.0...v0.2.1) (2026-07-08)


### Bug Fixes

* resolve Erhua mentioned member context across chats ([a5724c5](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/a5724c5b05f2352b37b97eac424badaadd90bab1))

## [0.2.0](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.1.7...v0.2.0) (2026-07-08)


### Features

* improve Erhua community identity context ([#33](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/33)) ([f4fbe22](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f4fbe2224f43f3c86cb3b44ab09f0da85b4bc1b2))

## [0.1.7](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.1.6...v0.1.7) (2026-07-08)


### CI / Deployment

* infer release restart targets ([#31](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/31)) ([7da4fc8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7da4fc8fada4ee46a0114e4e9f7021646e4e3a99))

## [0.1.6](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.1.5...v0.1.6) (2026-07-08)


### Bug Fixes

* resolve Erhua direct chat identity context ([#30](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/30)) ([f4d667d](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/f4d667debff628e9faadc96b91e96e1e9e38203e))


### CI / Deployment

* optimize deploy and review workflows ([#28](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/28)) ([bd8ec3c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/bd8ec3c50f72d2b99e32df8b3ef6fc28073d3045))

## [0.1.5](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.1.4...v0.1.5) (2026-07-07)


### Bug Fixes

* fail deploy runner on promotion errors ([#26](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/26)) ([84708df](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/84708df99e70700880995eb7c9806c6b57cf9797))

## [0.1.4](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.1.3...v0.1.4) (2026-07-07)


### Bug Fixes

* handle missing deploy result probes ([#24](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/24)) ([fd73a60](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/fd73a608604d0b4236591871bffa14db83bb8e53))

## [0.1.3](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.1.2...v0.1.3) (2026-07-07)


### Bug Fixes

* include cos fetch scripts in deploy bundle ([#22](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/22)) ([4ab1d7a](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/4ab1d7a2ce9faf74c687d956288805a4a4fd8ff9))

## [0.1.2](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.1.1...v0.1.2) (2026-07-07)


### Bug Fixes

* use cos deploy request pointer ([#20](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/20)) ([ef7be41](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ef7be414f5a95370bd416ded8d7ffa05f41704e7))

## [0.1.1](https://github.com/qintopia-agent-studio/qintopia-agent-os/compare/v0.1.0...v0.1.1) (2026-07-07)


### Bug Fixes

* include ci changes in release notes ([7f4f256](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/7f4f2569df531a6137222cf4235003cd5230fd5c))
* include ci changes in release notes ([6c33fc6](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6c33fc6afe5beacc6acea82d86daed7df6ec4c6f))
* skip release please pr body check ([#18](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/18)) ([843364c](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/843364ced16f01c15d203c70a19fa349116ea341))
* streamline release please ci gate ([#19](https://github.com/qintopia-agent-studio/qintopia-agent-os/issues/19)) ([87c97f8](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/87c97f85a7502a38364ab0d55289463b88c61558))


### CI / Deployment

* add release please changelog flow ([3888508](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/388850844f704c28a40692d0188f7288ac55d955))
* add release please changelog flow ([6405c40](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/6405c400119bd7799d2c3a3715f89d0edb6e1ad5))
* remove release assets from production deploy ([9150b87](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/9150b871700399267ca9cb6abcdf5094158a0d08))
* remove release assets from production deploy ([ec84783](https://github.com/qintopia-agent-studio/qintopia-agent-os/commit/ec8478380ebcbc26585826a1e5933ab8dcf06f5d))

## [Unreleased]

### Added

- Initialized the Qintopia Agent OS capability/plugin monorepo on the `master` branch.
- Added Conventional Commits enforcement with commitlint, a Husky `commit-msg` hook, and
  CI commit message validation.
- Added pnpm workspace configuration for Agent OS domains.
- Added root documentation for human, Codex, and Claude Code collaborators.
- Added Chinese counterparts for root collaboration docs.
- Added repository-wide formatting and Markdown lint tooling with Prettier and
  markdownlint-cli2.
- Added Changesets for future package-level release notes.
- Added migration plan at `docs/plans/active/monorepo-migration.md`.
- Added `.editorconfig`, `.gitattributes`, Prettier config, Markdown lint config, and
  expanded `.gitignore`.
- Added `CONTRIBUTING.md`, PR template, CODEOWNERS, and GitHub Actions CI for repository
  checks.
- Added documentation hubs at `docs/README.md` and `docs/README.zh-CN.md`.
- Added architecture, engineering, and operations indexes for the docs tree.
- Added an Agent OS architecture overview, collaboration model, package contract,
  migration policy, server change policy, and source document inventory.
- Added product scope, Agent OS domain model, Agent contracts, acceptance tests, runtime
  baseline, and reports index to complete the M3 documentation migration.
- Added M1 migration inventory records for local sources, server sources, runtime
  profiles, and Agent OS services.
- Added M2 registry schemas, domain indexes, package manifest templates, and
  `pnpm registry:check`.
- Added M4A `skills/qiwe` package metadata, registry entry, and server backup review.
- Imported the QiWe plugin source snapshot into `skills/qiwe` with docs, fixtures, and
  tests.
- Added M5 sidecar package contracts for `runtime/sidecar`, `runtime/postgres`,
  `mcp/context-server`, `mcp/message-store`, `workflows/activity-promotion`, and
  `deploy/sidecar`.
- Imported the reviewed sidecar source snapshot into the M5 package split, including
  Rust source, config templates, fixtures, migrations, data-design docs, MCP docs,
  workflow docs, deploy runbook, and smoke scripts.
- Added `pnpm test:sidecar` and `pnpm smoke:sidecar`.
- Added a sidecar monorepo cutover plan under `deploy/sidecar/docs/`.
- Added `pnpm policy:check` and M5.5 anti-drift policy documentation.
- Added deprecated package records and a decommission plan for WorkTool, WorkTool Hermes
  plugin, and OpenClaw.
- Added M6 Agent package contracts for `default`, `erhua`, `xiaoman`, `wenyuange`,
  `silaoshi`, `guanerye`, and `huabaosi`.
- Added M6.1 Agent profile templates, per-Agent capability notes, runtime notes, and an
  Agent capability matrix.
- Added `pnpm agents:check` for active Agent package and profile template validation.
- Added `pnpm secrets:check` for secret and runtime-state scanning.
- Added `pnpm deploy:preflight` and `pnpm deploy:preflight:ci` for non-mutating
  deployment gate validation.
- Added CI/CD gate documentation for repository checks, secret scanning, deployment
  preflight, and production-adjacent PR evidence.
- Added M5 runtime sidecar adoption closure documentation.
- Added `pnpm fmt:sidecar` and `pnpm check:sidecar` sidecar validation commands.
- Added M7 read-only decommission evidence for WorkTool, Xiaoqin WorkTool, and OpenClaw.
- Added M9 server cutover runbook for monorepo checkout, sidecar service cutover,
  deprecated runtime cleanup, acceptance, and rollback.
- Added the approved GitHub remote and expanded CODEOWNERS for Agent OS monorepo
  collaboration.
- Added M9 read-only server preflight findings and migration blockers.
- Recorded server bot SSH access for the Agent OS monorepo remote.
- Added M9.1 sidecar CI artifact build, manifest, checksum, upload, server fetch, and
  artifact-only smoke workflow.
- Added M9.3 sidecar systemd cutover plan and a non-mutating renderer for review-only
  monorepo-native unit files.
- Added `deploy/sidecar/scripts/postgres-schema-preflight.sh` and
  `pnpm deploy:postgres:schema:preflight` as a read-only M9 database schema gate.
- Added M9-D active service cutover evidence for the three owner-approved sidecar
  services now running from the monorepo checkout and verified CI artifact.
- Added `deploy/sidecar/scripts/github-app-git.sh` for GitHub App based private repo
  fetches without storing installation tokens in git remotes or config.
- Added `docs/operations/server-directory-plan.md` to define the target server
  filesystem, release/current model, Hermes runtime boundary, and legacy cleanup
  candidates.
- Added `deploy/sidecar/docs/m9f-legacy-reference-removal.md` and
  `pnpm deploy:m9f:check` for repository-side M9-F readiness validation.
- Added Tencent COS artifact distribution scripts, CI upload wiring, and
  `docs/operations/cos-artifact-distribution.md` so production servers can download
  verified sidecar artifacts from COS instead of GitHub artifact endpoints.
- Recorded the configured COS artifact bucket `qintopia-agent-os-artifacts-1305166808`
  in `ap-shanghai`; only COS upload/download credentials remain outside git.
- Added `docs/operations/release-current-model.md` for the M10 immutable release
  directory, `current`/`previous` symlink, rollback, and Hermes mount model.
- Added the server read-only COS CAM policy required for Lighthouse artifact downloads.
- Added the M9-F deploy runner and wrapper boundary to separate runtime artifact
  releases from reviewed operator script upgrades.
- Added `qintopia-agent-os-deploy-bundle`, a CI-built operator artifact containing the
  M9-F Hermes MCP wrapper, systemd renderer, runbooks, and Postgres migrations.
- Added PR-Agent GitHub Actions wiring, repository-specific PR-Agent review rules, and
  engineering documentation for AI-assisted PR review boundaries.
- Added `mcp/weather-provider` as the provider-level contract for QWeather/Open-Meteo
  fetch, timeout, normalization, and secret boundaries.
- Added the active `skills/qintopia-weather` implementation and package-local tests for
  the `qintopia_weather_lookup` capability.
- Added forecast-first Erhua morning weather broadcast fields to
  `skills/qintopia-weather` so day forecast and official warning status lead the 07:00
  group copy.
- Added the active `skills/knowledge-retrieval` implementation and package-local tests
  for WenYuanGe/Dify filtered answer basis and raw read wrappers.
- Added the adopting `skills/postgres-context` contract, sanitized fixtures, and
  validation gate for safe member context, Erhua answer context, and audited trainer
  memory writes.
- Added the active `skills/operations-intake` implementation and package-local tests for
  controlled complaint intake, sales handoff, proposal/demo drafts, disclosure
  filtering, and conversation summaries.
- Added repository-owned PR creation helpers for programming agents, including
  `pnpm pr:doctor`, `pnpm pr:bootstrap`, `pnpm pr:create`, and PR body validation.
- Added the production deploy runner contract, manual GitHub deploy request workflow,
  COS deploy request/result schemas, server pull-runner scripts, and
  `pnpm deploy:runner:check`.
- Added GitHub Release-published production deployment as the primary release
  entrypoint, including COS artifact upload and signed deploy request creation through
  the production environment.

### Changed

- Aligned the Erhua/Qintopia weather fixed-location default with the public `栗峪口村`
  point while keeping QWeather as the primary coordinate/grid weather source.
- Archived the completed monorepo migration execution log under
  `docs/plans/completed/monorepo-migration.md`; new work now starts from the current
  roadmap instead of editing historical migration status.
- Fixed pull request commit message validation so CI checks the PR head commit range and
  skips generated merge commits instead of linting GitHub's synthetic PR merge commit.
- Fixed push-event commit message validation so shallow GitHub Actions checkouts do not
  fall back to an invalid `HEAD~1..HEAD` range.
- Enforced completed pull request bodies in CI so empty PR templates cannot pass review
  checks.
- Folded the temporary `deploy:m9f:check` harness into the stable
  `deploy:release-model:check` validation path.
- Updated README, AGENTS, CLAUDE, CONTRIBUTING, docs indexes, and the PR template so
  collaborators and their programming agents follow the same branch, documentation, and
  production-boundary rules.
- Documented that PR-Agent is advisory only and cannot replace CI, CODEOWNERS, branch
  protection, or owner review.
- Changed `skills/qintopia-tools` variants to delegate operations intake handlers to the
  dedicated `skills/operations-intake` capability while keeping stable Hermes tool
  names.
- Split Erhua weather behavior out of `skills/qintopia-tools` so the Hermes plugin keeps
  only the registration shell and delegates to `skills/qintopia-weather`.
- Split WenYuanGe/Dify retrieval behavior out of `skills/qintopia-tools` so the Hermes
  plugin keeps stable tool registration and delegates to `skills/knowledge-retrieval`.
- Updated `qintopia-tools` dependency loading to resolve delegated skill packages from
  explicit Agent OS skills/release directories or release/current layouts instead of a
  single hard-coded relative path.
- Aligned operations-intake and qintopia-tools external send production boundaries with
  their returned `qiwe_send_direct_message` action requests, and added a package check
  to block future boundary drift.
- Sanitized qintopia-tools operations-intake missing-package fallback schemas and tool
  responses so delegated package load failures do not expose local candidate paths.
- Moved migration status out of root README and agent rule files; root docs now link to
  the migration plan instead of embedding transient state.
- Linked the English and Chinese root READMEs and connected root collaboration files to
  the docs hub.
- Updated collaborator reading paths to include product scope, Agent OS design, and
  runtime baseline documents.
- Marked M1 inventory complete in the migration plan and linked the inventory from the
  documentation hub.
- Marked M2 registry contract complete and wired registry validation into `pnpm check`.
- Marked M4 first skill adoption in progress.
- Marked M4 first skill adoption complete.
- Added `pnpm test:qiwe` to the repository check path.
- Marked M5 runtime sidecar adoption in progress and registered the new sidecar package
  contracts in the domain registries.
- Wired sidecar tests and no-credential sidecar smokes into `pnpm check`.
- Marked the migrated sidecar deploy script as a legacy snapshot rather than the current
  monorepo-native production deploy entrypoint.
- Wired anti-drift policy checks into `pnpm check`.
- Marked M7 WorkTool decommission in progress and registered deprecated audit packages.
- Marked M6 active Agents adoption in progress and registered the active Agent package
  contracts.
- Extended anti-drift policy checks to block live Hermes runtime state under `agents/*`.
- Marked M6 Agent adoption complete.
- Wired secret scanning and CI-safe deployment preflight into `pnpm check`.
- Strengthened GitHub Actions CI to install Node.js, pnpm, Python, and Rust before
  running the full repository check path.
- Marked M8 CI/CD deployment gate complete.
- Marked M5 runtime sidecar adoption complete.
- Marked the adopted M5 runtime, MCP, workflow, and deploy package records as active
  monorepo contracts while keeping server cutover and Huabaosi shadow adoption out of M5
  scope.
- Marked M7 WorkTool decommission classification complete while deferring all server
  cleanup to final migration.
- Marked M9 server cutover prepared while keeping all server mutations blocked until an
  owner-approved migration window.
- Updated M9 runbook to deploy a CI-built sidecar artifact instead of requiring Node.js,
  pnpm, or Rust builds on the production server.
- Pinned sidecar CI checks and artifact builds to Rust 1.75.0 to match the sidecar
  `rust-version`, with `rustfmt` installed for the sidecar format gate.
- Upgraded GitHub Actions workflow actions to Node.js 24-compatible major versions.
- Optimized CI wall-clock time by running the `sidecar-artifact` upload in parallel with
  `pnpm check` on `master` pushes, while keeping deployment gated to successful workflow
  runs for the approved commit SHA.
- Removed broad Cargo target caching and deferred Rust dependency caching until it can
  run cleanly with the pinned Rust 1.75.0 toolchain.
- Added sidecar CI artifact pruning so GitHub keeps only the latest two
  `qintopia-message-sidecar-linux-x86_64-gnu` artifacts.
- Wired `pnpm deploy:systemd:check` into repository validation so M9 unit rendering
  stays artifact-based and does not drift back to server-local builds.
- Hardened `deploy/sidecar/scripts/fetch-ci-artifact.sh` so GitHub API credentials are
  passed through a temporary curl config file instead of process arguments.
- Extended deploy preflight to guard artifact credential handling and require the M9
  Postgres schema preflight path.
- Extended deploy preflight to block COS SecretId/SecretKey values from being passed
  through COSCLI transfer command arguments.
- Changed the M9 artifact download path to prefer GitHub App installation tokens, with
  `GITHUB_TOKEN` kept only as a fallback for emergency or one-off downloads.
- Updated M9 migration state after production database migrations passed; the database
  gate cleared before the active systemd service family was repointed, while real
  external adapter enablement remained blocked on reviewed allowlists/config.
- Updated the M9 migration state after the active systemd service family cutover passed;
  production remains pinned to the approved artifact SHA until a later approved repoint.
- Hardened the M9 systemd renderer and deploy preflight so all rendered sidecar service
  units include `QINTOPIA_SIDECAR_MIGRATIONS_DIR`.
- Documented the GitHub App `Contents: read` path as the replacement direction for the
  server bot SSH alias.
- Updated migration planning to treat M9-D as a partial cutover, with M9-F required to
  remove remaining `/home/ubuntu/qintopia-msg-sidecar` worker and MCP references.
- Clarified that direct `qintopia-agent-os-artifacts/<sha>` service paths are a
  transition model and that future releases should use immutable release directories
  with stable `current` and `previous` symlinks.
- Reframed the adopted standalone sidecar deployment docs as historical rollback
  evidence and pointed deploy contributors to the current M9 runbook plus M10
  release/current server plan.
- Updated the Hermes `mcp-context` wrapper so its default resolution path uses verified
  artifacts or release/current instead of the legacy standalone checkout.
- Documented `pnpm deploy:m9f:check` as temporary M9 scaffolding that must be removed or
  folded into stable deploy checks after M9 completes.
- Changed the M9 artifact distribution direction to COS-first: GitHub Actions remains
  the builder and audit artifact source, while Tencent COS becomes the default server
  download path.
- Changed COS CI upload configuration so bucket, region, and prefix use explicit
  non-secret workflow defaults while only SecretId and SecretKey come from GitHub
  Secrets.
- Clarified COS artifact distribution docs for Tencent Cloud Lighthouse servers and the
  upload CAM permissions COSCLI may require for object writes and multipart upload.
- Documented the official COSCLI command path for COS artifact distribution and the
  reason `TencentCloud/cos-action@v1` is not used in the Node.js 24 GitHub Actions
  workflow.
- Changed Tencent COS upload to explicit opt-in with `TENCENT_COS_UPLOAD_ENABLED=true`
  so `master` CI still produces the GitHub Actions artifact while the GitHub-hosted
  runner to COS network path remains unverified.
- Added optional `TENCENT_COS_ENDPOINT` support for COSCLI bucket configuration so a
  future direct GitHub Actions upload can use COS Global Acceleration after the bucket
  setting is enabled.
- Added CI-side Tencent COS artifact pruning so COS keeps the latest two sidecar
  artifact SHA directories, matching the GitHub Actions artifact retention policy.
- Corrected M9/M10 deployment docs so routine server releases use COS artifacts and
  release/current promotion instead of server-side `git fetch` or `git checkout`.
- Recorded the read-only server COS validation blocker: the current server key receives
  COS `403` on bucket-root `HEAD` before object download.
- Recorded the successful server-side read-only COS artifact validation for
  `0782f6d0f3f46d1285444f9a21f1669791be1d5e` after the server CAM policy was corrected.
- Recorded M9-F preflight and unit diff findings, including the deploy-runner wrapper
  blocker that must be resolved before worker or Hermes MCP repointing.
- Recorded the server `/tmp` wrapper preflight proving the reviewed Hermes MCP wrapper
  can resolve the COS-readonly artifact without falling back to
  `/home/ubuntu/qintopia-msg-sidecar`.
- Changed M9-F planning so wrapper, renderer, runbook, and migration files come from a
  COS deploy bundle instead of server-side `git fetch`.
- Extended COS upload, fetch, and prune scripts to support both `sidecar` and
  `deploy-bundle` artifact types with latest-two retention for each.
- Split the deploy bundle into its own `deploy-bundle-artifact` CI job so M9-F operator
  files can be published and verified independently from the Rust sidecar runtime
  artifact job.
- Recorded successful M9-F deploy bundle COS publication and server-side read-only
  validation for the approved `55d9f4e` deploy bundle.
- Corrected the M9-F execution plan so deploy bundles are release assembly inputs and
  production services move to `qintopia-agent-os-releases/current` instead of a
  deploy-bundle cache path.
- Split artifact publication into an opt-in `Artifacts` workflow and changed CI so
  docs-only changes run only the light gate instead of Rust/runtime builds.
- Published and server-validated the first opt-in `Artifacts` release candidate for
  `13a3957`, assembled it under `qintopia-agent-os-releases/<sha>`, and corrected the
  M9-F render instructions so worker units point through `release/current` for rollback.
- Completed the M9-F worker cutover for the six already-active `qintopia-agentos-*`
  workers, moving them from `/home/ubuntu/qintopia-msg-sidecar` to
  `qintopia-agent-os-releases/current` with rollback backups and post-cutover checks.
- Completed the remaining M9-F runtime repoint by moving Hermes `qintopia-context` MCP
  and the three `qintopia-message-*` services onto `qintopia-agent-os-releases/current`;
  active process and unit references to the old sidecar checkout/artifact paths are now
  clear.
- Added the M10-A Hermes profile runtime inventory, anchoring the next migration order
  for collab MCP, shared `qintopia-tools`, Erhua `qiwe-platform`, Huabaosi
  `qintopia-base-read`, and M11/M12 cleanup gates.
- Added the adopting `mcp/qintopia-collab` package boundary and registry entry for the
  next Hermes collab MCP migration step.
- Imported the reviewed `qintopia-collab-mcp` command into
  `mcp/qintopia-collab/bin/qintopia-collab-mcp` with source SHA256 evidence and a
  package-local Python compile check.
- Added `qintopia-collab-mcp` to the deploy bundle payload so the next M10-B release can
  repoint Huabaosi, Silaoshi, and Xiaoman from the server-local `.hermes/scripts`
  command to a release-managed command path.
- Completed the M10-B production repoint for Huabaosi, Silaoshi, and Xiaoman
  `qintopia-collab-mcp`, moving all three MCP processes to
  `qintopia-agent-os-releases/current` with profile config backups and old-script Python
  process references cleared.
- Imported M10-C `qintopia-tools` active profile variants for Erhua, Xiaoman, and
  Wenyuange under `skills/qintopia-tools/variants/*`, with a package manifest, source
  snapshot notes, and a no-cache syntax validation check.
- Added `skills/qintopia-tools` to the deploy bundle payload so a future M10-C release
  can assemble release-managed Hermes plugin variants before any profile repoint.
- Completed the M10-C production repoint for Wenyuange, Xiaoman, and Erhua
  `qintopia-tools`: published and server-verified the deploy bundle for `e722773`,
  assembled immutable release
  `/home/ubuntu/qintopia-agent-os-releases/e7227734f6e84493f7709290d615297daf8d1165`,
  moved `current` to that release, and changed the three profile plugin directories to
  release/current symlinks with per-profile import smoke and service checks.
- Added `skills/qiwe` to the deploy bundle payload, guarded QiWe context MCP fallback
  paths in deploy preflight, and completed the M10-D production repoint for Erhua
  `qiwe-platform`: published and server-verified the deploy bundle for `9968190`,
  assembled immutable release
  `/home/ubuntu/qintopia-agent-os-releases/99681909149fde4f16daa3af941a750d1f239860`,
  moved `current` to that release, and changed Erhua `qiwe-platform` to a
  release/current symlink with service and sidecar checks.
- Adopted the M10-E Huabaosi `qintopia-base-read` plugin as `skills/feishu-base`,
  preserving the runtime plugin name while removing hardcoded Feishu/Base credentials,
  adding package docs/tests/checks, and packaging it in the deploy bundle for the next
  release/current repoint.
- Completed the M10-E production repoint for Huabaosi `qintopia-base-read`: published
  and server-verified the deploy bundle for `16496c8`, assembled immutable release
  `/home/ubuntu/qintopia-agent-os-releases/16496c8d4bfb13ed26d080727a4c812f9c2e0487`,
  moved `current` to that release, migrated the required Base identifiers into Huabaosi
  runtime env, and changed the profile plugin directory to a release/current symlink
  with service, tool registration, sidecar, and cache-free package checks.
- Completed M10-F profile template planning by documenting the future profile bundle
  shape, keeping `SOUL.md` and `config.yaml` out of the current deploy bundle, and
  adding a profile-bundle check that blocks live runtime state from agent templates.
- Added the M11 legacy path archive-readiness record, marking low-risk legacy
  directories as archive-ready while keeping WorkTool, Xiaoqin, and OpenClaw behind
  decommission-batch gates.
- Added the M12 low-risk legacy archive record with archive path, validation evidence,
  rollback command, and remaining WorkTool/Xiaoqin/OpenClaw decommission scope.
- Added the M12-B OpenClaw decommission record with archive path, nginx route cleanup,
  validation evidence, and rollback notes.
- Added the M12-C WorkTool and current Xiaoqin WorkTool runtime decommission record with
  archive path, validation evidence, rollback notes, and future Xiaoqin boundary.
- Added the current roadmap at `docs/plans/active/current-roadmap.md` after completing
  the monorepo migration and legacy cleanup.
- Added programming-agent guardrails for Codex, Claude Code, and similar agents,
  including branch, documentation-first, package placement, production-boundary, and
  language/toolchain rules.
- Added `pnpm collaboration:check` to enforce collaboration documentation, branch, and
  language/toolchain guardrails.
- Added copy-pastable programming-agent prompts to the English and Chinese root READMEs.
- Added Hermes profile bundle, release manifest, rollback, and smoke package contracts.
- Added Erhua reviewed profile bundle input templates for future low-risk dry-runs.
- Added capability package boundaries for Qintopia weather, knowledge retrieval, and
  Postgres context while keeping `skills/qintopia-tools` as the compatibility package.
- Added workflow package contracts for Erhua consultation, Xiaoman activity signal,
  visual asset request, and Si Laoshi daily operations.
- Added MCP adapter contracts for Feishu and Postgres.
- Added runtime package contracts for Hermes, systemd, and nginx.
- Added replay fixture directories for weather, operations, QiWe, and Xiaoman.
- Added inventory and CI tool contracts plus package-level validation scripts for the
  new package boundaries.
- Added `docs/engineering/change-routing-index.md` so programming agents can localize
  common feature, Agent, workflow, MCP, runtime, deploy, and database changes before
  editing.

### Fixed

- Added `dist` to markdownlint ignores so local deploy-bundle verification artifacts do
  not make `pnpm check:light` fail after `pnpm artifact:deploy-bundle`.
- Fixed the Tencent COS prune script file mode and added a deploy preflight guard that
  requires directly executed deployment shell scripts to be committed as executable.
- Fixed COSCLI installer stdout so CI upload scripts receive only the installed binary
  path, not checksum verification text.
- Hardened COS artifact upload and fetch scripts so SecretKey values are used only while
  writing temporary COSCLI config, transfer commands no longer pass credentials through
  `cp` arguments, and COSCLI failures include non-secret diagnostics.
- Added sanitized COSCLI failure output so CI can distinguish bucket configuration,
  permission, and object upload errors without printing COS credentials.
- Added sanitized COSCLI detail-file output for failed uploads so deploy-bundle COS
  failures expose the underlying object-level error without printing credentials.
- Added sanitized COSCLI detail-file output for failed downloads so server-side COS read
  failures can be diagnosed without printing read-only credentials.
- Fixed COSCLI temporary config initialization so upload and fetch scripts create the
  config file before calling `config add` or `config set`.
- Corrected COSCLI authentication setup to use `config set --mode SecretKey` for
  temporary config auth and keep `cp` transfer commands credential-free.
- Added command-level COSCLI timeouts so COS upload/download hangs fail with sanitized
  diagnostics instead of waiting for the whole GitHub Actions job timeout.
- Tuned COSCLI CI uploads with smaller multipart parts and explicit transfer threads so
  sidecar release binaries do not rely on a slow single-stream upload path.

- Added a compressed `qintopia-message-sidecar.tar.gz` release bundle for COS transport;
  server fetch still extracts and verifies the original binary with `SHA256SUMS`.
- Archived the M11 low-risk legacy server paths into
  `/home/ubuntu/qintopia-agent-os-backups/m12-low-risk-20260706T011023Z` without
  permanent deletion, leaving WorkTool, Xiaoqin, and OpenClaw for separate decommission
  batches.
- Clarified that the current Xiaoqin WorkTool runtime is decommission scope, while
  future Xiaoqin work remains possible through a new non-WorkTool Agent integration.
- Retired the remaining server OpenClaw path by archiving residual adapter files,
  disabled units, env/state files, root user unit residue, and removing active nginx
  routes to legacy port `18557`.
- Retired the remaining WorkTool and current WorkTool-bound Xiaoqin runtime by archiving
  the server gateway directory, Xiaoqin runtime profile, and disabled user units.
