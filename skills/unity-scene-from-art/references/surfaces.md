# 顶点色、UV 贴图与光照

## 先查真实数据

在本机以后台方式打开可信的 Blender 工作副本。`$Blender`、`$blend` 和 `$skill` 使用实际绝对路径。报告使用新路径。[检查脚本](../scripts/scene_mesh.py)只读网格，不保存源文件。

```powershell
& $Blender --background --factory-startup --disable-autoexec $blend --python-exit-code 1 --python "$skill/scripts/scene_mesh.py" -- --out ./mesh-report.json
if ($LASTEXITCODE -ne 0) { throw 'Mesh audit failed' }
```

查看 `details` 中数据块名、实例、颜色属性、UV 层和退化三角形。根据需求在 `--` 后追加选项。

| 选项 | 检查内容 |
| --- | --- |
| `--require-color Pigment` | 每个原始网格都有此名称的颜色属性。另查属性类型、作用域、Alpha 数值和着色器读取方式 |
| `--require-uv 'Roof*' --require-uv 'Wall*'` | 按大小写匹配网格数据块名。无匹配、缺 UV0 或 UV 三角形退化时失败。用 `'*'` 覆盖全部网格 |
| `--unit` | 对以上指定的图集网格检查 UV0 在 0 到 1 内。整张平铺纹理可跨单位边界，分开检测 |

脚本按源网格统计，含复用实例。存在修改器时另查求值后的导出副本。检查不能判断视觉方向、纹素密度、岛间漏色、意图外重叠或材质是否采样。还要在 FBX 回导和 Unity 里看实际棋盘格。

## 选择并制作 UV0

- 低细节的树冠、石块和远景可用顶点色。记录颜色空间、逐顶点或逐角点、AO 是否已乘入 RGB、Alpha 是否编码类别。在 Blender、FBX 回导和 Unity 对照固定几处颜色与分类边界，检查重复变暗和透明度误用。
- 先选主楼的一坡屋顶和一面墙。瓦片、砖缝、木纹有方向时，按部件建面并同时记录面索引、原点和局部切向。沿檐口走 U，沿坡面走 V，墙体沿高度走 V。端面、折角、窗框和屋脊各自展开。生成式建模时在拓扑稳定后写入每个面角的 UV。
- 在 Blender 脚本中把本技能 `scripts` 加入 `sys.path`，在对象模式下调用 `mesh.update()` 后执行下例。`wall_face_ids` 是局部 XZ 平面上宽 2、高 1 的墙面索引。`origin` 是左下角，两轴要正交，向量长度对应完整面板或一块平铺单元。

```python
from scene_mesh import panel_uv
panel_uv(mesh, wall_face_ids, origin=(0, 0, 0), u=(2, 0, 0), v=(0, 0, 1),
         rect=(0.01, 0.01, 0.49, 0.49))
```

- 函数按底部为零的坐标写第一层 UV，已有 UV0 时只改选中的面。新建层时逐组补齐所有需要采样的面。`rect` 是已扣除留边的图集区域，按分辨率和 mip 层级预留扩边像素。整张纹理重复可省略 `rect` 并设 `repeat=True`，配合 Repeat 采样。普通重复采样会跨越图集分区。
- 圆塔、树干等曲面沿背面切缝并拆出顶底盖。复杂模型手工展开，统一纹素密度，检查棋盘格的方向、比例和接缝。重复模块可有意共用纹理区域。单独烘焙时按目标准备无重叠布局。保留光照贴图 UV 通道。
- 为每种表面记录 FBX、材质槽、纹理路径、颜色空间和参数。颜色图按项目使用 sRGB，遮罩按数据读取，法线按法线贴图导入并检查切线。保存外部纹理依赖，禁止把原画混入可发布纹理。

## 从材质到像素

Unity 导入后查 `Mesh.HasVertexAttribute` 的 `TexCoord0` 和 `Color`。检查每个材质槽的纹理、Shader 属性和实际采样代码。使用自定义 URP 着色器时，顶点阶段读 `TEXCOORD0` 和 `COLOR`，用空闲插值寄存器把 UV 传至片元。采样要在相应材质分支执行。保留 Alpha 的原用途。

若顶点色已含底色与 AO，可用线性中灰为中性的细节图调制底色。在线性工作空间里 0.5 约对应 sRGB 字节值 188。下例假设纹理、采样器、强度和 UV 均已声明。用中性纹理、强度 0 和强度 1 分别验证。全彩底图应明确由哪些通道提供底色和 AO，避免重复相乘。

```hlsl
half3 detail = SAMPLE_TEXTURE2D(_DetailMap, sampler_DetailMap, input.uv).rgb;
half3 albedo = pigment.rgb * lerp(1.0h, 2.0h * detail, saturate(_DetailStrength));
```

若项目中存在 `four_realms`，先查 `blender/forms.py` 和源文件的 `Pigment`。原流程用逐角点颜色，RGB 含局部遮蔽，Alpha 分地表、水、发光等类别。改造前核对以下位置。

1. `blender/check.py` 曾禁止所有外部图片。确需贴图时按清单验证允许的纹理及指纹，保留排除原画的检查。
2. `FourRealmsFbx.cs` 关闭模型材质导入，`Pipeline.Import` 可统一覆盖材质。按材质分配表绑定纹理，或给统一材质分配共用图集。复验生成器重建后贴图仍在。
3. `Cartography.shader` 中有隐藏的 `_BaseMap` 属性。查顶点输入、插值和片元采样路径。仅有该属性无法证明纹理已显示。

## 逐步调光

1. 固定同一机位、画幅、曝光和资产，保留基准图。从原图物体的亮暗面和投影确定主光方向。先调平行光、软阴影、天光与地面反弹，再给窗户、洞口等加少量局部光。检查阴影距离和漏光。
2. 在相机空间量前、中、远景的深度，再设距离雾起止。贴地雾根据世界高度和低频噪声控制，强度以仍能分辨近处路网为准。检查水面、发光和提前返回的着色器分支，避免漏雾或重复叠雾。验证关闭雾后各层的实际效果。
3. URP 下核对相机 HDR、后处理开关、Volume 的层、权重和覆盖选项。按画面需要对照关闭色调映射、Neutral 与 ACES，留意亮窗、屋顶饱和度和暗部细节。最后微调曝光、Bloom 和暗角。其他管线沿用其原生方案。
4. 将参数和 Profile 存入新场景版本或生成器输入，勿更改其他场景共用的 Profile。比较相机实际渲染和独立重载图，检查 HDR 到 sRGB 的转换。分别记录主光、雾和后处理的可见影响，避免仅凭 Inspector 数值宣称生效。
