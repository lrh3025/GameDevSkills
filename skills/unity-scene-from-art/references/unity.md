# 在 Unity 中搭建和重载

先核对 `ProjectSettings/ProjectVersion.txt`、渲染管线、打开的 Unity 实例和未保存的场景。编辑器已打开时优先用现有实例、项目工具或 Unity MCP 操作，先确认实例指向目标工程。不要强关编辑器或对同一工程开启第二个实例。需要离线验证时可用有完整依赖的隔离工程副本。以下批处理都需要可用图形设备。

## 路径一　已有 SceneWorkflow

在 Unity 工程根目录检查脚本和参数。以下为该工作流的命令约定。`harbor` 是示例编号，按实际项目替换。新编号使用小写字母开头、最长 40 位的字母数字、短线或下划线组合。

```powershell
./SceneWorkflow/run.ps1 -Mode new -Key harbor -Source $artPath
# 先完成标注并保存 plan.json，再选择需要的阶段
./SceneWorkflow/run.ps1 -Mode blockout -Key harbor
./SceneWorkflow/run.ps1 -Mode build -Key harbor
$version = (Get-Content -LiteralPath ./SceneWorkflow/scenes/harbor/latest.txt -Raw).Trim()
./SceneWorkflow/run.ps1 -Mode verify -Key harbor -Revision $version
```

- `new` 仅用于新图。保留 `SceneWorkflow/scenes/<key>/plan.json` 中版本、图名、尺寸与指纹。有 `bluebell` 或 `model_test` 时可参考其完整方案和透视示例。`-Mode build` 会同时生成灰盒。工具窗口在 `Tools → Scene Workflow`。
- 场景有专用的 `blender/build.py` 与 `blender/check.py` 时可走下列入口。新图先按需求编写场景的布景与建模脚本。回传手改副本还需 `blender/exchange.py`。二选一，使用空闲的 `rNNN`。先另存工作方案和用户变更。

```powershell
# 保留手工修改
./SceneWorkflow/run-blender.ps1 -Key harbor -Revision r002 -Blender $Blender -EditedBlend $editedBlend
# 从脚本另起版本
./SceneWorkflow/run-blender.ps1 -Key harbor -Revision r003 -Blender $Blender
```

- 查看脚本实际执行的导出、重载、构建和复验步骤，避免重复执行。`sources/rNNN` 表示 Blender 源版本，Unity 的 `vNNN` 独立递增。Unity 内拖动物件不会自动写回原文件。编辑共享 FBX、材质或 Shader 会影响依赖它们的旧版本。
- 仅调光且项目生成器支持 `lighting.json` 时，先检查现有参数、Shader 和 Profile，再修改工作版光照文件并执行 `build` 和 `verify`。不要重新生成模型。
- 从 `latest.txt` 确认本轮成功版本，检查日志和 `Assets/SceneWorkflow/Generated/<key>/vNNN/Scene.unity`。对照 `SceneWorkflow/scenes/<key>/reviews/vNNN/` 下的 `index.html`、归档方案、图片与 `report.json`。复验旧版时明确指定版本，使用对应快照。

## 路径二　无现成生成器的静态项目

附带 [SceneArtBridge.cs](../assets/SceneArtBridge.cs) 是可选的 Unity Editor 模板，供静态 FBX 或 Prefab 布景、保存和重新渲染。先检查管线和编译兼容性。模板提供一个主光，具体材质、地形建模、雾和后处理按工程实现。已有工具能处理时沿用原入口。

1. 由[布局示例](layout.md)准备 `plan.json`，通过 [scene_layout.py](../scripts/scene_layout.py) 生成 `layout.json`。使用有效的 `Assets/` 路径和正斜杠。使用静态网格，去掉内嵌相机、灯、蒙皮和行为脚本。各项用 `kind: "prefab"`，`prefab` 指向实际资源。可选 `group` 用单层分组名。
2. 可选顶层 `landscapePrefab` 以世界原点导入完整地形。路、坡面等事先做成网格。此模板不生成程序化 `paths`、`groundSize`、`modelShader` 和特殊物件。若方案包含这些内容，回到项目工具或补齐专用实现。
3. 可选单件 `material` 或顶层 `landscapeMaterial` 指定单材质覆盖。多槽模型保留原 Prefab 配置。单件中 `"requireUV":true` 和 `"requireColor":true` 用于要求存在指定通道。`"textureSlot":"_BaseMap"` 要求各材质在该槽绑定纹理，按实际 Shader 改名。材质与网格的可见效果另做看图复核。
4. 先查工程中有无 `SceneArt.Bridge` 和重名文件。确认无冲突后，复制模板到 `Assets/Editor/SceneArtBridge.cs`。已存在且内容一致时可直接复用。不要覆盖已有编辑器代码。

下面在 Windows 的工程根目录运行。`$Unity` 和 `$Python` 使用本机可执行文件路径，`$skill` 为本技能根目录。生成和重载分别启动独立的 Unity 进程，保留日志。修改 `$id` 新建下一版。只复验时更换 `$shot`，循环只执行 `Capture`。

```powershell
$project = (Resolve-Path .).Path
$layout = (Resolve-Path ./layout.json).Path
$id = 'harbor01'
$shot = 'take01'
foreach ($mode in @('Build','Capture')) {
    $log = Join-Path $project "$id-$mode-$shot.log"
    $argsList = @('-batchmode','-quit','-projectPath',('"{0}"' -f $project),
        '-logFile',('"{0}"' -f $log),'-executeMethod',"SceneArt.Bridge.$mode",
        '-sceneId',$id,'-sceneLayout',('"{0}"' -f $layout),'-shot',$shot)
    $job = Start-Process -FilePath $Unity -WindowStyle Hidden -ArgumentList $argsList -Wait -PassThru
    $marker = if ($mode -eq 'Build') { 'SCENE_SAVED' } else { 'SCENE_CAPTURED' }
    if ($job.ExitCode -ne 0 -or !(Select-String -LiteralPath $log -SimpleMatch $marker -Quiet)) {
        throw "Inspect $log"
    }
}
$review = "./SceneArtReviews/$id/$shot"
& $Python "$skill/scripts/scene_layout.py" ./plan.json --report "$review/report.json"
if ($LASTEXITCODE -ne 0) { throw 'Review disagrees with plan' }
```

- `-sceneId` 和 `-shot` 用英文字母开头，最长 60 位，可含数字、短线和下划线。新建会写 `Assets/Art_<id>.unity` 和 `SceneArtReviews/<id>/layout.json`。重载读取该快照，生成 `<shot>/main.png`、`main-angle.png` 和 `report.json`。已使用的输出路径会被拒绝。保留模板创建的相机、层级名和物件 ID。
- 命令行校验比较原图尺寸、已提供的指纹、ID 集合、底部位置和报告的回投误差。默认容差为 `--tolerance 0.001` 世界单位和 `--max-px 0.1` 原画像素。它无法判断标注本身是否正确。核对时使用同一版原图和方案。

## 看图验收

- 主机位按原画宽高比实拍。模板最长边为 2048 像素，测量时换回源分辨率。对齐地平线、屋檐、塔顶、河岸和道路轮廓，单独报告关键外框偏差。斜侧机位水平转 47° 并改变俯角。出现悬空、穿插、遮挡、单面壳或地形缺口时回查模型与支撑。
- 比较源文件与 Unity 的实例数、网格、三角形、材质槽、贴图和实际画面。检查漏件、洋红材质、纯色帧和局部过曝。解释导出三角化、实例复用或合批引起的统计差异。保留可复验的截图、日志和参数。
- 若要求运行时验收或真机性能，再通过实际入口测试。编辑器重载与离线渲染只覆盖静态场景。
