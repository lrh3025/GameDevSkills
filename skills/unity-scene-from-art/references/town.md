# SceneBuilder/Town 审核与拼装

仅适用于使用这套工具的项目。其他场景参考[制作管理](production-management.md)，按其自身分区、预算和审批方式执行。以下为小镇的操作说明与规则摘要。实际执行以本轮授权和该项目实时记录为准。

## 领取与派工

1. 正式制作先确认审核根目录、原图指纹和工程，读 `SceneBuilder/Town/README.md`，拼装另读 `04-assembly/README.md`。非正式审核副本的拼装任务限只读核对，不写文件、不启动 Unity。只授权查询队列时直接按指定入口读取，报告可执行项与阻塞即止。只做派工的会话把读取和制作交给执行方。
2. 在审核根用 `node ./01-identification/store.js 拼装`，或用下面的 Node 示例。阶段名显式选 `分拆`、`三视图`、`模型`、`拼装`。从同目录 `Town-review.jsonp` 恢复审核事实，不执行数据文件。不要用当前页面的阶段、自动唤醒缓存或聊天次序推断下一项。

```js
const store = require('./01-identification/store.js')
const q = store.readQueue('拼装')
console.log(q.rules, q.ready, q.waiting, q.review)
```

3. 只做投递编号仍在 `ready` 中的一项。`waiting` 查前序，`review` 查待审。模型返修优先。分拆、三视图按原制作会话接续。模型、拼装由调度用 `collaboration.spawn_agent` 和 `fork_turns="none"` 一次派一个独立子 agent，不另建桌面聊天，不转发长历史。用 `wait_agent` 等到该 agent 最终结束，进度消息或超时继续等。调度只简报，不接管制作或顺带领下一项。由审核程序重读后再决定是否投递。浏览器能查看结果，自动唤醒依赖桌面程序。
4. 每次执行前、提交前读 `readQueue(阶段).rules`，保留编号、版本和适用对象。记录的 `history` 只取末版且启用者。停用后不回退到上一启用版。规则启停与编辑只约束本阶段尚未交付的工作，不派单、不扩大既有意见范围。旧总体意见中已转为规则的内容只作历史。**拼装 ticket 不含规则版本**，票据相同也要重新检查规则。

## 规则管理中的制作要求

以下编号用于追查阶段归属，不能替代实时规则。跨阶段只传递已确认的方案和资产约束，不能因读到模型规则就擅改已审模型。

| 阶段与编号 | 在对应阶段落实与核验 |
| --- | --- |
| 分拆 R001 | 建筑作为整体交付。树可用部件组合出变化，具体按已批方案，如共用树干与冠团。石子、草丛、灌木等地面修饰做成可复用小片 |
| 三视图 R004 | 小镇按已批分拆中的“地面贴花”执行特别扁平物免三视图的规则，混合件只豁免贴花部分。坡地和有立面轮廓的物件仍按方案走 |
| 模型 R002、R003 | 叶、花等优先简单双面片与颜色键裁切，检查黑边。屋瓦、墙面细节和缝隙用纹理，曲面按可见轮廓控制段数 |
| 模型 R005、R006 | 单件三角面严格低于建筑 5,000、树 2,000、地面植被 500。按目标画面核查图像内容、尺寸、读图和缩小效果 |
| 模型 R007 | 以改前共用关系为准。改图集联动所有在用件含已通过件，成组提交、逐件复核。仅改网格且共用图不变保留其他件 |
| 模型 R008 | 俯视用途删除朝下的面。镜头拓展到透视巡游时，复查台阶侧面、拱内沿和背面剔除，发现漏底回到实际责任范围修正 |
| 拼装 R009 | 边界尽量平滑，避免狭长条。核对道路、路口与地形归属，成对检查公共边，逐像素排查漏划和重叠 |
| 拼装 R010 | 大片干净地面用符合区域特征的贴花打破重复，如城镇车辙、石板磨痕、林地落叶。对照目标视距，保留必要留白 |
| 拼装 R011 | 拼接先核对几何与接点，再用模型、植被、修饰物和贴花过渡。主视和斜视检查硬色边、穿插、漏底与通行空间 |

## 只执行本次任务

**前三阶段。** 分拆按 `splitRevision` 和完整受影响清单走 `01-identification/Submit-Split.ps1`。被并入的部分通过 `integratedFrom` 传给接收件。三视图按原画取样与批准分拆交新版本。单件模型按 `reference`、`modelTargets`、`keepModels` 和改前 `textureGroups` 执行，导出图集后再读队列。详见项目 README 和可用的 `$concept-art-to-3d`。涉及前序的意见保留原编号，回到最早受影响的阶段逐级复核。

**拼装。** 从匹配的 `ready` 条目保留 `key`、`ticket`、`nextRevision`、`partition`、`models`、`opinions`、`rules`，按任务另取 `zones` 或 `parts`。以下的版本号均来自该对象，不能因别的任务已有同号目录而跳号或覆盖目录。

| 任务 | 交付范围 |
| --- | --- |
| `plan` | 只交 `04-assembly/<版>/partition.json` 和 `partition.svg`。按 `zones` 核对五个编号、名称、完整多边形与元素。保留原图尺寸、指纹及坐标换算。用 `node ./04-assembly/tools/render-partition.cjs <版>` 生成图，核对范围和五个高亮入口，不启动 Unity |
| 逐区 | 按 `town → lava → cemetery → forest → bay`，每区单独通过再继续。城镇先标定共用机位、坐标、支撑面及接缝。其他区沿用标定，按底面和接点划归。区域根置于世界原点，相机和主光留在独立场景 |
| 图 02 `lava` | 熔岩高地与旱原含枯草、残骨，只交一个 `lava.prefab` 和一个 `lava.unity`。核对 C07、E01、C02、A07、E06 的批准引用，C02/C07 可按项目规则直接用批准材质贴合地形。旧 `wastes` 只供追溯，保留 `assembly.legacy` |
| `all` | 同时满足 `all` 在 `ready`、五区均同意、`parts` 与已批方案匹配。逐个核实区域文件指纹、GUID 和场景实际引用，五个预制体各一次，避免展开、重复、使用局部旧件或直接改上游。统一总场景相机与光照，复查跨区接缝 |

从 `models` 按单件键和批准版取实际预制体，尊重异名映射和同元素不同版。若在 `UnityCheck` 验收，核对运行资源、材质、脚本和原 `.meta`，获准接入主工程时检查 GUID 冲突，排除测试用 Editor 代码。不得退回旧件凑齐依赖。

Unity 输出根为 `Assets/SceneBuilder/Town/Assembly/<版>/`，证据根为 `04-assembly/<版>/`。

- 区域交 `Parts/<key>.prefab` 与 `Parts/<key>.unity`，证据交 `parts/<key>.png`、同尺度 `<key>-art.png`、`<key>-oblique.png`。
- 合场交 `MercenaryTown.unity`、`map.png`、`oblique.png`、可编辑 Blender 副本及验证记录。需要定位时 `placements.js` 用 Unity 实际投影换算至原图坐标，保留出框事实。独立重开后看图验收，按意见补充动态实录。

## 拼装交回

重新读队列。任务不在 `ready`，或票据、版本、前序、意见不符时立即停止，保留在途文件，不用新票提交旧稿。仅当这些条件仍满足时，再对比规则并落实本轮仍适用的要求。下面的 `$job` 是领取时保存的原条目，`$result` 写明改动、保留项、实测与限制。

```powershell
$submission = @{
    Key = $job.key
    Ticket = $job.ticket
    Revision = $job.nextRevision
    Message = $result
}
& ./01-identification/Submit-Assembly.ps1 @submission
```

预检成功只说明可提交。确认仍满足条件且本轮授权写回，再执行 `& ./01-identification/Submit-Assembly.ps1 @submission -Commit`。脚本与审核工具共用写锁。禁止整份替换旧快照。回读 `saved`、任务键、版本、审核状态、各条意见和画面链接，首稿待审核、返修及已回应的待处理意见待复核。到此停止。
