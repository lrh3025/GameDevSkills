// Optional Unity Editor template for static FBX/Prefab maps. Copy under Assets/Editor.
// Run Build and Capture in separate batch invocations. Never overwrites an earlier scene or review.
#if UNITY_EDITOR
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;

namespace SceneArt
{
    public static class Bridge
    {
        [Serializable] sealed class Placement
        {
            public string id, group, kind, prefab, material, textureSlot;
            public Vector3 position, size;
            public float x, y;
            public float yaw;
            public bool requireUV, requireColor;
        }
        [Serializable] sealed class Layout
        {
            public int width, height;
            public string sha256, landscapePrefab, landscapeMaterial, modelShader;
            public float groundSize;
            public Road[] paths;
            public float span, pitch, yaw, fov, distance, importYaw;
            public bool perspective;
            public Placement[] items;
        }
        [Serializable] sealed class Road { public float width; }
        [Serializable] sealed class Entry
        {
            public string id;
            public Vector3 position;
            public float anchorErrorPx;
        }
        [Serializable] sealed class Report
        {
            public string scene, sourceHash, unity;
            public int width, height, renderers;
            public long triangles;
            public List<Entry> items = new List<Entry>();
        }

        static string Arg(string flag)
        {
            var args = Environment.GetCommandLineArgs();
            int i = Array.IndexOf(args, flag);
            if (!Application.isBatchMode || i < 0 || i+1 >= args.Length)
                throw new ArgumentException("Batch mode requires " + flag);
            return args[i+1];
        }

        static string Key(string flag)
        {
            string key = Arg(flag);
            if (!Regex.IsMatch(key, @"\A[a-zA-Z][a-zA-Z0-9_-]{0,59}\z")) throw new ArgumentException(flag);
            return key;
        }

        static string SceneFile => "Assets/Art_" + Key("-sceneId") + ".unity";
        static string Folder => "SceneArtReviews/" + Key("-sceneId");

        static T Asset<T>(string path) where T : UnityEngine.Object
        {
            if (string.IsNullOrEmpty(path) || !path.StartsWith("Assets/",StringComparison.Ordinal) ||
                path.Contains("..") || path.Contains("\\")) throw new ArgumentException("Invalid asset path " + path);
            var asset = AssetDatabase.LoadAssetAtPath<T>(path);
            if (!asset) throw new FileNotFoundException(path);
            return asset;
        }

        static Transform Import(string path, string material, Transform parent, float correction)
        {
            var asset = Asset<GameObject>(path);
            if (asset.GetComponentInChildren<Camera>(true) || asset.GetComponentInChildren<Light>(true) ||
                asset.GetComponentInChildren<SkinnedMeshRenderer>(true) || asset.GetComponentInChildren<MonoBehaviour>(true))
                throw new InvalidDataException("Use a static mesh prefab without embedded cameras, lights or behaviours: " + path);
            var model = ((GameObject)PrefabUtility.InstantiatePrefab(asset,parent)).transform;
            model.RotateAround(parent.position,Vector3.up,correction);
            PrefabUtility.RecordPrefabInstancePropertyModifications(model);
            var renderers = model.GetComponentsInChildren<MeshRenderer>();
            if (!renderers.Any()) throw new InvalidDataException("No active mesh in " + path);
            if (!string.IsNullOrEmpty(material))
            {
                var mat = Asset<Material>(material);
                foreach (var r in renderers)
                {
                    if (r.sharedMaterials.Length > 1) throw new InvalidDataException("Preserve the individual prefab materials: "+path);
                    r.sharedMaterial = mat;
                    PrefabUtility.RecordPrefabInstancePropertyModifications(r);
                }
            }
            return model;
        }

        public static void Build()
        {
            string raw = File.ReadAllText(Arg("-sceneLayout"));
            var p = JsonUtility.FromJson<Layout>(raw);
            if (File.Exists(SceneFile) || Directory.Exists(Folder)) throw new IOException("Choose a new -sceneId");
            if (p == null || p.distance <= 0 || p.span <= 0 || p.width <= 0 || p.height <= 0 || p.items == null || p.items.Length == 0)
                throw new InvalidDataException("Use scene_layout.py --out to resolve the plan");
            if (p.groundSize > 0 || p.paths?.Length > 0 || !string.IsNullOrEmpty(p.modelShader)
                || p.items.Any(it=>!string.IsNullOrEmpty(it.kind) && it.kind!="prefab"))
                throw new InvalidDataException("Use the project generator for procedural items, roads, terrain or modelShader. The static bridge takes meshes and materials.");
            var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            var camera = new GameObject("Map Camera").AddComponent<Camera>();
            camera.tag = "MainCamera";
            camera.orthographic = !p.perspective;
            camera.orthographicSize = p.span * .5f;
            camera.fieldOfView = p.fov;
            camera.nearClipPlane = .03f;
            camera.farClipPlane = Mathf.Max(100, p.distance*10);
            camera.clearFlags = CameraClearFlags.SolidColor;
            camera.backgroundColor = new Color(.38f,.52f,.63f);
            var q = Quaternion.Euler(p.pitch,p.yaw,0);
            camera.transform.SetPositionAndRotation(q * (Vector3.back*p.distance),q);
            var sun = new GameObject("Key light").AddComponent<Light>();
            sun.type = LightType.Directional;
            sun.transform.rotation = Quaternion.Euler(47,-60,0);
            sun.color = new Color(1,.91f,.8f);
            sun.shadows = LightShadows.Soft;
            RenderSettings.sun = sun;
            if (!string.IsNullOrEmpty(p.landscapePrefab))
                Import(p.landscapePrefab,p.landscapeMaterial,new GameObject("Landscape").transform,p.importYaw);

            var root = new GameObject("Layout").transform;
            foreach (var it in p.items)
            {
                var group = string.IsNullOrEmpty(it.group) ? "Objects" : it.group;
                if (group.Contains("/")) throw new InvalidDataException("Group cannot contain /");
                var parent = root.Find(group);
                if (!parent)
                {
                    parent = new GameObject(group).transform;
                    parent.SetParent(root,false);
                }
                var pivot = new GameObject(it.id).transform;
                pivot.SetParent(parent,false);
                var model = Import(it.prefab,it.material,pivot,p.importYaw);
                var renderers = model.GetComponentsInChildren<MeshRenderer>();
                var bounds = renderers[0].bounds;
                foreach (var r in renderers) bounds.Encapsulate(r.bounds);
                if (bounds.size.y < 1e-6f) throw new InvalidDataException("Zero height: "+it.id);
                float k = it.size.y > 0 ? it.size.y / bounds.size.y : 1;
                var basePoint = new Vector3(bounds.center.x,bounds.min.y,bounds.center.z);
                model.localPosition = (model.position-basePoint)*k;
                model.localScale *= k;
                PrefabUtility.RecordPrefabInstancePropertyModifications(model);
                pivot.SetPositionAndRotation(it.position, Quaternion.Euler(0,it.yaw,0));
            }
            if (!EditorSceneManager.SaveScene(scene,SceneFile)) throw new IOException(SceneFile);
            Directory.CreateDirectory(Folder);
            File.WriteAllText(Folder+"/layout.json",raw);
            Debug.Log("SCENE_SAVED "+SceneFile);
        }

        public static void Capture()
        {
            string output = Folder + "/" + Key("-shot");
            if (Directory.Exists(output)) throw new IOException("Choose a new -shot");
            var p = JsonUtility.FromJson<Layout>(File.ReadAllText(Folder+"/layout.json"));
            var scene = EditorSceneManager.OpenScene(SceneFile, OpenSceneMode.Single);
            var roots = scene.GetRootGameObjects();
            var camera = roots.Single(o=>o.name=="Map Camera").GetComponent<Camera>();
            var root = roots.Single(o=>o.name=="Layout").transform;
            camera.aspect = (float)p.width/p.height;
            var expected = Quaternion.Euler(p.pitch,p.yaw,0);
            if (camera.orthographic==p.perspective || Quaternion.Angle(camera.transform.rotation,expected)>.05f ||
                Vector3.Distance(camera.transform.position,expected*(Vector3.back*p.distance))>.001f ||
                Mathf.Abs(p.perspective ? camera.fieldOfView-p.fov : camera.orthographicSize*2-p.span)>.001f)
                throw new InvalidDataException("Camera framing changed");
            if (!string.IsNullOrEmpty(p.landscapePrefab))
            {
                var land = roots.Single(o=>o.name=="Landscape").transform;
                if (land.childCount==0 || PrefabUtility.GetPrefabAssetPathOfNearestInstanceRoot(land.GetChild(0).gameObject)!=p.landscapePrefab)
                    throw new InvalidDataException("Missing landscape");
            }
            var report = new Report {scene=SceneFile, width=p.width, height=p.height, sourceHash=p.sha256, unity=Application.unityVersion};
            if (root.Cast<Transform>().Sum(group => group.childCount) != p.items.Length)
                throw new InvalidDataException("Unexpected number of placements");
            foreach (var it in p.items)
            {
                var pivot = root.Find((string.IsNullOrEmpty(it.group) ? "Objects" : it.group)+"/"+it.id);
                if (!pivot || pivot.childCount!=1 || PrefabUtility.GetPrefabAssetPathOfNearestInstanceRoot(pivot.GetChild(0).gameObject)!=it.prefab)
                    throw new InvalidDataException("Missing instance: "+it.id);
                if (Quaternion.Angle(pivot.rotation,Quaternion.Euler(0,it.yaw,0))>.05f)
                    throw new InvalidDataException("Orientation changed: "+it.id);
                var renderers = pivot.GetChild(0).GetComponentsInChildren<MeshRenderer>();
                if (renderers.Length == 0) throw new InvalidDataException(it.id);
                float bottom = renderers.Min(r=>r.bounds.min.y);
                float height = renderers.Max(r=>r.bounds.max.y) - bottom;
                if (Mathf.Abs(bottom-pivot.position.y)>.001f || (it.size.y>0 && Mathf.Abs(height-it.size.y)>.001f))
                    throw new InvalidDataException("Mesh base or height changed: "+it.id);
                foreach (var r in renderers)
                {
                    var mesh = r.GetComponent<MeshFilter>().sharedMesh;
                    if (!string.IsNullOrEmpty(it.material) && r.sharedMaterial != Asset<Material>(it.material))
                        throw new InvalidDataException("Material changed: "+it.id);
                    if (it.requireUV && !mesh.HasVertexAttribute(VertexAttribute.TexCoord0) ||
                        it.requireColor && !mesh.HasVertexAttribute(VertexAttribute.Color))
                        throw new InvalidDataException("Missing vertex data: "+it.id);
                    if (!string.IsNullOrEmpty(it.textureSlot) && r.sharedMaterials.Any(m=>!m || !m.HasProperty(it.textureSlot) || !m.GetTexture(it.textureSlot)))
                        throw new InvalidDataException("Missing texture: "+it.id);
                }
                var uv = camera.WorldToViewportPoint(pivot.position);
                if (uv.z < camera.nearClipPlane || uv.z > camera.farClipPlane)
                    throw new InvalidDataException("Outside depth range: "+it.id);
                var pixel = new Vector2(uv.x*p.width,(1-uv.y)*p.height);
                report.items.Add(new Entry {id=it.id,position=pivot.position,anchorErrorPx=Vector2.Distance(pixel,new Vector2(it.x,it.y))});
            }
            foreach (var r in roots.SelectMany(o=>o.GetComponentsInChildren<MeshRenderer>()))
            {
                var mesh = r.GetComponent<MeshFilter>().sharedMesh;
                if (!r.enabled || !mesh || r.sharedMaterials.Length==0 || r.sharedMaterials.Any(m=>!m || !m.shader || !m.shader.isSupported || ShaderUtil.ShaderHasError(m.shader)))
                    throw new InvalidDataException("Check mesh/material: "+r.name);
                report.renderers++;
                for (int i=0;i<mesh.subMeshCount;i++)
                    if (mesh.GetTopology(i)==MeshTopology.Triangles) report.triangles+=mesh.GetIndexCount(i)/3;
            }
            Directory.CreateDirectory(output);
            bool async = ShaderUtil.allowAsyncCompilation;
            try
            {
                ShaderUtil.allowAsyncCompilation=false;
                Shot(camera,p,output+"/main.png");
                var turn = Quaternion.Euler(Mathf.Min(80,p.pitch+14),p.yaw+47,0);
                camera.transform.SetPositionAndRotation(turn*(Vector3.back*p.distance),turn);
                Shot(camera,p,output+"/main-angle.png");
                File.WriteAllText(output+"/report.json",JsonUtility.ToJson(report,true));
                Debug.Log("SCENE_CAPTURED "+output+" max_anchor_px="+report.items.Max(i=>i.anchorErrorPx));
            }
            finally { ShaderUtil.allowAsyncCompilation = async; }
        }

        static void Shot(Camera camera, Layout plan, string path)
        {
            float k = Mathf.Min(1,2048f/Mathf.Max(plan.width,plan.height));
            int w = Mathf.Max(1,Mathf.RoundToInt(k*plan.width)), h = Mathf.Max(1,Mathf.RoundToInt(k*plan.height));
            var previous = RenderTexture.active;
            var target = RenderTexture.GetTemporary(w,h,24,RenderTextureFormat.DefaultHDR);
            var srgb = RenderTexture.GetTemporary(w,h,0,RenderTextureFormat.ARGB32,RenderTextureReadWrite.sRGB);
            var pixels = new Texture2D(w,h,TextureFormat.RGB24,false);
            try
            {
                camera.targetTexture = target;
                camera.Render();
                camera.Render();
                Graphics.Blit(target,srgb);
                RenderTexture.active = srgb;
                pixels.ReadPixels(new Rect(0,0,w,h),0,0);
                pixels.Apply();
                var rgb = pixels.GetPixels32();
                if (rgb.All(x=>x.Equals(rgb[0])) || rgb.Count(x=>x.r>235 && x.g<26 && x.b>235)>rgb.Length*.95f)
                    throw new InvalidDataException("Uniform or magenta capture: "+path);
                File.WriteAllBytes(path,pixels.EncodeToPNG());
            }
            finally
            {
                camera.targetTexture=null;
                RenderTexture.active=previous;
                RenderTexture.ReleaseTemporary(target);
                RenderTexture.ReleaseTemporary(srgb);
                UnityEngine.Object.DestroyImmediate(pixels);
            }
        }
    }
}
#endif
