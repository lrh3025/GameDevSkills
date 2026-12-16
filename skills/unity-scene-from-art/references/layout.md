# 原图、布局与本机 Blender

## 读取画面

1. 在 Unity 的 `Assets` 外保存原图、方案和评审记录。记录原始像素尺寸、SHA-256、画幅是否裁切。制作缩略图标注时把坐标换回原图。沿地平线、平行边收束和近远相同物体的大小选择正交或透视。
2. 用一个可靠尺寸确定比例，再用另一个交叉检查。正交相机中，一根直立且上下可见的柱子，高度为 H，投影高度占画面比例 r，画幅高度初值为 `H × cos(俯角) / r`。画风故意变形时优先满足用户指定的镜头和主地标，记录偏差。
3. 以道路交点、主楼入口、高台边缘、桥头等为锚点。分开标注主体、支撑面、前景遮挡和远景。坐标原点在左上，x 向右、y 向下。取底面中心，厚物体的轮廓最低点通常更靠前。`silhouette` 用独立量取的左、上、右、下边界，不能从成图反填。
4. 道路用有序中心线和宽度。围墙在入口断开，台阶上下端贴合不同支撑面。对遮挡、背面和非水平地面说明假设。灰盒先检查门、路、阶梯和地标之间的负空间，再加散布细节。

## 最小静态方案

下例保存为 `plan.json`。替换为实际使用的 Unity 资源路径。实际原图相对路径放在顶层 `image`，可加入 `sha256` 固定输入。示例省略了文件依赖，可先测试坐标计算。已有项目使用自己的完整字段和校验规则。

```json
{
  "width":800, "height":600, "span":7.5,
  "pitch":32, "yaw":-18, "perspective":true, "fov":45, "importYaw":0,
  "items":[
    {"id":"HouseA","kind":"prefab","group":"Town","prefab":"Assets/Models/House.fbx",
     "x":288,"y":299,"yaw":0,"size":{"x":2.5,"y":2,"z":2}},
    {"id":"HouseB","kind":"prefab","group":"Town","prefab":"Assets/Models/House.fbx",
     "x":530,"y":348,"elevation":0.15,"yaw":31,"size":{"x":1.25,"y":1,"z":1}}
  ]
}
```

- 角度均为度。相机看向原点，`pitch` 为向下俯角，取 0 到 90 之间。`span` 为过原点且垂直于相机视线的画幅高度，使用世界单位。`fov` 为透视垂直视角。`yaw` 为绕 Unity Y 轴的水平角。`importYaw` 单独修正导入方向。
- ID 全局唯一且不含斜杠。`elevation` 是底部所在水平面的世界 Y 坐标。`size` 依次表示宽、高、深。附带模板只按高度等比缩放，宽深用于核对。斜坡、悬桥和洞穴需要另做射线与地形求交或分段估计高度。地平线以上的点不可硬投到地面。
- 将 `$skill` 设为本技能目录绝对路径，`$Python` 设为可用 Python 3。脚本仅使用标准库。`--out` 只创建新文件，省略时可在终端检查结果。`position` 是生成结果，修改输入应重新计算。

```powershell
& $Python "$skill/scripts/scene_layout.py" ./plan.json --out ./layout.json
if ($LASTEXITCODE -ne 0) { throw 'Layout failed' }
```

## 用 Blender 构建

先核对 `& $Blender --version`。按本图编写或调整建模脚本，使用 `--background --factory-startup --disable-autoexec --python-exit-code 1 --python` 执行可信脚本。布景脚本可使用下列代码。`skill_dir`、`plan_path` 为调用方传入的路径，`cam` 是无父级的新相机，`make_instance` 由场景实现，返回已定尺寸、原点在底面中心的对象。

```python
import bpy, json, math, sys
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(skill_dir) / "scripts"))
from scene_layout import solve, set_blender_camera

layout = solve(json.loads(Path(plan_path).read_text("utf-8-sig")))
set_blender_camera(bpy.context.scene, cam, layout)
for item in layout["items"]:
    obj = make_instance(item)
    pos = item["position"]
    obj.location = (pos["x"], pos["z"], pos["y"])
    obj.rotation_mode = 'XYZ'
    obj.rotation_euler = (0, 0, -math.radians(item["yaw"]))
bpy.context.view_layer.update()
```

1. 先做大轮廓。高台按边界挤出侧壁，沿中心线生成带宽的道路，转弯和坡度处补分段。建筑分基座、墙体、屋顶、门窗和装饰。树木分枝干、冠层和根部。按画面尺度控制细节，给散布固定种子并避开道路。
2. 用 Collection 分地形、分区和可独立移动的物体。重复件共享网格，单独改形前复制网格。对称轴、门朝向和底面中心统一。保存含相机、分组、实例及颜色或贴图的完整 `.blend`。变换和修改器优先在导出副本应用。
3. 每个独立模型用局部原点、零旋转和单位缩放导出一次。地形保留世界位置和子网格，整体导出为 `landscapePrefab`，不要再把这些件加入单件列表。建议先用带正面标记的非对称资产测试单位、左右、法线、贴地和朝向。只在一个环节补偿水平轴向。
4. Blender 4.5 静态网格可先试以下参数。选中目标网格，确认目标文件为新路径。多种颜色属性时指定要导出的活动颜色。把 FBX 导回空场景核对实际结果，按项目调整设置。

```python
result = bpy.ops.export_scene.fbx(
    filepath=str(fbx_path), use_selection=True, object_types={'MESH'},
    axis_forward='-Z', axis_up='Y', apply_scale_options='FBX_SCALE_UNITS',
    bake_space_transform=True, bake_anim=False, colors_type='SRGB',
    prioritize_active_color=True, mesh_smooth_type='FACE')
if 'FINISHED' not in result:
    raise RuntimeError(result)
```

5. 新进程重开源文件，核对网格对象数、共享数据数、三角面数、尺寸、相机和材质通道。移动过实例时从当前底面中心重新投影到标注坐标，更新朝向、支撑高度和缩放，保留原图测量框作为对照。用新版本保存工作方案与导出件，避免下次重建丢失手工调整。
