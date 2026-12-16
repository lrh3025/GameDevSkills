# 使用 Blender 复验静态资产

## 运行

使用本机 Blender 的后台模式，脚本已在 Blender 4.5.3 测试。脚本自行载入输入，启动时不传默认场景或额外模型。对每个文件使用单独的空输出目录。它不会另存模型。若用户仅要二维稿，跳过这些命令。

在 PowerShell 中，将 `$skill` 设为本技能根目录，`$blender` 指向本机 Blender 可执行文件。下例使用用户级技能目录和 PATH 中的 Blender，也可换成绝对路径。

```powershell
$skill = Join-Path $HOME '.codex/skills/concept-art-to-3d'
$blender = (Get-Command blender -ErrorAction Stop).Source
$tool = Join-Path $skill 'scripts/audit_asset.py'
$run = @('--background','--factory-startup','--disable-autoexec','--python-exit-code','1','--python',$tool,'--')
& $blender @run --input './House.blend' --out './review/source' --views
if ($LASTEXITCODE -ne 0) { throw '检查未通过，请查看日志和本次报告' }
```

每次运行生成 `audit.json`。检查未通过时返回非零退出码，先读报告中的 `errors` 与 `notes`。启动失败、输入无效、图像无法渲染等异常可能只有日志。不要把无报告解释成通过。

## 根据约束选参数

| 参数 | 用途 |
| --- | --- |
| `--input`、`--out` | 必填。输入一个 .blend、.glb 或 .fbx，设置本次报告目录 |
| `--views` | 临时创建等比例相机，保存 front.png、left.png、top.png。相机方向参见[视图约定](views.md)。分别检查实际相机投影的网格尺寸和渲染的半透明度轮廓。宽、高、进深对应轴的几何差异超过 0.01 像素或轮廓差异超过 1 像素会报错 |
| `--ppu 160 --samples 12` | 指定成图每场景单位像素数、Cycles 采样数。缺省使最长轴约 1024 像素，使用 8 次采样。渲染密度与纹理密度相互独立 |
| `--max-triangles N` | 检查三角面上限。按场景中各网格对象求和 |
| `--one-atlas 512` | 仅在采用该配置时启用。核验每个网格恰有一个 UV 通道、全部坐标在 0 到 1、一个在用材质、一张相应尺寸的方形图像。GLB 另查原始 TEXCOORD_0、图像数和材质数 |
| `--packed` | 检查图像内嵌。适用于要求打包的 .blend 或 .glb。使用外部贴图的 FBX 省略 |
| `--tile X Y W H` | 配合 `--one-atlas` 输入图集像素矩形，左上角为原点，范围不含边距。只选实际材质区域，避免把有意拉宽的边条与墙面合算 |
| `--max-stretch 1.03` | 仅用于选定矩形，限制每个三角形两条主方向纹理密度的比值。比例旋转、翻转不影响它。先确认贴图里的源图案本身没有变形 |
| `--density 40 --tolerance 0.05` | 限制该区域的单位长度像素数及相对容差，默认容差 5%。等比例缩放仍会改变密度，因而单查拉伸不足以证明砖块大小一致 |
| `--probe left u0 v0 u1 v1` | 可重复。按世界空间的画面水平轴、垂直轴给出矩形，与图集 UV 无关。沿视线取 48 × 48 条射线，输出最近命中的网格名、面序号与计数。用 front 对应 X、Z，left 对应 −Y、Z，top 对应 X、Y |

## 医院案例的复查方式

以下参数只用于本次医院的 UV 区域与尺寸。新资产从实际图集布局和模型坐标重新取值。示例从含有 Hospital.blend 的目录运行，沿用上面的 `$run`。

```powershell
$budget = @('--one-atlas','512','--max-triangles','2802','--tile','3','160','187','132','--max-stretch','1.03','--density','40')
& $blender @run --input Hospital.blend --out review/blend @budget --packed --views --ppu 94 --samples 4 --probe front -2.18 2.705 -0.36 4.19 --probe left -1.216 2.852 0.402 4.0 --probe left 1.882 2.635 2.315 4.897
if ($LASTEXITCODE -ne 0) { throw '请查看源模型报告' }
& $blender @run --input Hospital.glb --out review/glb @budget --packed
if ($LASTEXITCODE -ne 0) { throw '请查看 GLB 报告' }
& $blender @run --input Hospital.fbx --out review/fbx @budget
if ($LASTEXITCODE -ne 0) { throw '请查看 FBX 报告' }
```

旧墙面把各自的宽高分别铺满 187 × 132 像素，最大拉伸约 1.905。修正版将 10 面墙按同一密度展开，山墙和纹理一起旋转。测得 22 个墙面三角形的比例约 1.000，密度约 40。若只测到几面墙，即使比例合格，也要先查漏选。

正视探针应命中老虎窗顶或侧壁，避开朝左的窗脸。左视窗脸应可见，近檐应遮住重合的远檐。用源文件的部件、面号或已有面标签对应 `probes[].first_hits`。FBX 或 GLB 的三角化会重新编号。

## 读报告时的边界

- 比较 `source_unique_vertices`、`evaluated_vertices`、`triangles` 与 `parts`。医院去重有 1,532 个源顶点，按实例展开为 2,084 个，GLB 分开法线与纹理接缝后为 4,794 个导出位置条目，三角面均为 2,802。顶点数不同本身不能证明冗余。检查异常部件是否还有内部面、共面重叠和无效细分。
- 检查 `images` 的路径、尺寸、哈希和 `packed_matches_disk`。文件哈希不同可能由重新编码引起，必要时再比对像素。单一图像可被多次采样。在用图像按材质输出连接的图像节点统计，复杂节点组需人工追踪。脚本不判断发光接线、法线方向、图案设计和运行时绘制次数。
- 统计当前视图层的网格对象与视口求值结果。若存在场景地面、隐藏集合、非网格、实例集合、几何节点或不同渲染级别的修改器，先用隔离副本明确实际导出范围。检查脚本不负责自动修改或删除这些内容。
- 三视图使用正面朝 −Y、Z 向上的世界坐标，保留原灯光，缺灯时临时补光，关闭合成器。`geometry_difference_px` 比较顶点投影，`extent_difference_px` 比较相邻像素间插值得到的 50% Alpha 边界，同时保留原始整数宽高。仅轮廓异常时复查边缘覆盖率、透明度、采样和细小构件。射线按几何判断，忽略透明材质和着色器位移。
- 矩形检查使用第一套 UV 的原始坐标。按三角形的顶点是否位于所选区域判定，可能漏过顶点全在区域外的跨区大面。请结合 UV 叠图检查边界。非恒等主纹理变换需换算到真实采样空间。通过三视图外框对齐只证明投影尺寸可比，原画还原度仍需视觉审查。
