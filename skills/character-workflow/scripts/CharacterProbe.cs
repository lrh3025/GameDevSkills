// Editor-only, copied into a disposable project by unity_probe.py.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;
using UnityEngine.Animations;
using UnityEngine.Playables;
using Object = UnityEngine.Object;

public static class CharacterProbe
{
    [Serializable] public class Request {
        public string model, rig;
        public string[] sources, loops, once;
        public int limit, samples;
    }
    [Serializable] public class ClipResult {
        public string source, name;
        public float length, fps, maxBoneAngle, maxVertexDelta;
        public int samples;
        public bool loop, human;
    }
    [Serializable] public class Report {
        public string unity = Application.unityVersion, rig, avatar, status;
        public int skins, vertices, maxInfluences, missingMaterials, missingShaders, unweighted;
        public List<string> materials = new List<string>(), textures = new List<string>();
        public bool avatarValid, human;
        public List<ClipResult> clips = new List<ClipResult>();
        public List<string> errors = new List<string>(), warnings = new List<string>();
    }

    static void Inspect(GameObject model, Request q, Report r)
    {
        var importer = AssetImporter.GetAtPath(q.model) as ModelImporter;
        r.rig = importer.animationType == ModelImporterAnimationType.Human ? "Humanoid" : importer.animationType.ToString();
        if (q.rig != "auto" && !r.rig.Equals(q.rig, StringComparison.OrdinalIgnoreCase))
            r.errors.Add("Unexpected rig: " + r.rig);
        if (importer.animationType != ModelImporterAnimationType.Human &&
            importer.animationType != ModelImporterAnimationType.Generic)
            r.errors.Add("Expected a Humanoid or Generic model.");
        var animator = model.GetComponentInChildren<Animator>(true);
        var av = animator ? animator.avatar : null;
        r.avatar = av ? av.name : "";
        r.avatarValid = av && av.isValid;
        r.human = av && av.isHuman;
        if (!animator || !r.avatarValid || (r.rig == "Humanoid" && !r.human))
            r.errors.Add("Missing Animator or invalid Avatar.");
        var seenMaterials = new HashSet<int>();
        foreach (var s in model.GetComponentsInChildren<SkinnedMeshRenderer>(true)) {
            var m = s.sharedMesh;
            if (!m || m.vertexCount == 0) { r.errors.Add(s.name + ": missing geometry"); continue; }
            ++r.skins;
            r.vertices += m.vertexCount;
            if (s.bones.Length == 0 || s.bones.Length != m.bindposeCount || s.bones.Any(b => !b))
                r.errors.Add(s.name + ": missing bones or bindpose mismatch");
            var weights = m.GetBonesPerVertex();
            if (weights.Length != m.vertexCount) r.errors.Add(s.name + ": weight data unavailable");
            for (int i = 0; i < weights.Length; i++) {
                if (weights[i] == 0) r.unweighted++;
                r.maxInfluences = Math.Max(r.maxInfluences, (int)weights[i]);
            }
            if (s.sharedMaterials.Length < m.subMeshCount)
                r.missingMaterials += m.subMeshCount - s.sharedMaterials.Length;
            foreach (var mat in s.sharedMaterials) {
                if (!mat) r.missingMaterials++;
                else if (!mat.shader || mat.shader.name == "Hidden/InternalErrorShader") r.missingShaders++;
                else {
                    if (!seenMaterials.Add(mat.GetInstanceID())) continue;
                    var label = mat.name + " / " + mat.shader.name + " @ " + AssetDatabase.GetAssetPath(mat);
                    r.materials.Add(label);
                    foreach (var prop in mat.GetTexturePropertyNames()) {
                        var tex = mat.GetTexture(prop);
                        if (tex) r.textures.Add(label + " / " + prop + " -> " + AssetDatabase.GetAssetPath(tex));
                    }
                }
            }
        }
        if (r.skins == 0 || r.unweighted > 0 || r.maxInfluences > q.limit)
            r.errors.Add("No skinned meshes, missing weights or influence limit exceeded.");
        if (r.missingMaterials + r.missingShaders > 0)
            r.warnings.Add("Material or shader dependencies incomplete in isolated project.");
    }

    // Evaluate imported clip on the actual imported mesh. A clip name alone proves no motion.
    static void Sample(GameObject model, AnimationClip clip, ClipResult row, Request q, Report r)
    {
        if (clip.legacy || clip.length <= 0 || clip.frameRate <= 0 || clip.empty || (clip.humanMotion && !r.human)) {
            r.errors.Add(clip.name + ": empty, legacy or incompatible clip"); return;
        }
        var go = Object.Instantiate(model);
        var graph = PlayableGraph.Create("CharacterProbe");
        var scratch = new Mesh();
        try {
            var animator = go.GetComponentInChildren<Animator>(true);
            animator.cullingMode = AnimatorCullingMode.AlwaysAnimate;
            animator.applyRootMotion = false;
            var skins = go.GetComponentsInChildren<SkinnedMeshRenderer>(true).Where(s => s.sharedMesh).ToArray();
            var bones = skins.SelectMany(s => s.bones).Where(b => b != null).Distinct().ToArray();
            var output = AnimationPlayableOutput.Create(graph, "Output", animator);
            var source = AnimationClipPlayable.Create(graph, clip);
            output.SetSourcePlayable(source);
            graph.SetTimeUpdateMode(DirectorUpdateMode.Manual);
            graph.Play();
            Quaternion[] initial = null;
            var poses = new Dictionary<int, Vector3[]>();
            for (int i = 0; i < q.samples; i++) {
                source.SetTime(clip.length * i / (double)(q.samples - 1));
                graph.Evaluate(0);
                if (i == 0) initial = bones.Select(b => b.localRotation).ToArray();
                for (int k = 0; k < bones.Length; k++)
                    row.maxBoneAngle = Mathf.Max(row.maxBoneAngle, Quaternion.Angle(initial[k],bones[k].localRotation));
                foreach (var skin in skins) {
                    scratch.Clear();
                    skin.BakeMesh(scratch);
                    var verts = scratch.vertices;
                    int id = skin.GetInstanceID();
                    if (i == 0) poses[id] = verts;
                    if (verts.Length != skin.sharedMesh.vertexCount) throw new Exception("Incomplete bake: " + skin.name);
                    for (int v = 0; v < verts.Length; v++) {
                        if (!float.IsFinite(verts[v].sqrMagnitude)) throw new Exception("Non-finite vertex: " + skin.name);
                        row.maxVertexDelta = Mathf.Max(row.maxVertexDelta, (verts[v] - poses[id][v]).magnitude);
                    }
                }
                row.samples++;
            }
            if (row.maxVertexDelta < 0.000001f)
                r.warnings.Add(clip.name + ": no sampled local mesh deformation. Verify bindings or intentional static/rigid motion.");
        } finally {
            graph.Destroy();
            Object.DestroyImmediate(scratch);
            Object.DestroyImmediate(go);
        }
    }

    public static void Run()
    {
        var report = new Report();
        var root = Directory.GetParent(Application.dataPath).FullName;
        try {
            var q = JsonUtility.FromJson<Request>(File.ReadAllText(Path.Combine(root, "request.json")));
            var model = AssetDatabase.LoadAssetAtPath<GameObject>(q.model);
            if (!model) throw new Exception("Model failed to import: " + q.model);
            Inspect(model, q, report);
            var names = new HashSet<string>();
            foreach (var path in q.sources) {
                var clips = AssetDatabase.LoadAllAssetsAtPath(path).OfType<AnimationClip>()
                    .Where(c => !c.name.StartsWith("__preview__", StringComparison.OrdinalIgnoreCase)).ToArray();
                if (path != q.model && clips.Length == 0) report.errors.Add("No clips in " + path);
                foreach (var c in clips) {
                    if (!names.Add(c.name)) report.errors.Add("Duplicate clip: " + c.name);
                    var row = new ClipResult {source=path, name=c.name, length=c.length, fps=c.frameRate,
                        loop=c.isLooping, human=c.humanMotion};
                    report.clips.Add(row);
                    if ((q.loops.Contains(c.name) && !row.loop) || (q.once.Contains(c.name) && row.loop))
                        report.errors.Add("Unexpected loop setting: " + c.name);
                    if (report.avatarValid && report.skins > 0) Sample(model, c, row, q, report);
                }
            }
            foreach (var expected in q.loops.Concat(q.once))
                if (!names.Contains(expected)) report.errors.Add("Missing clip: " + expected);
            if (report.clips.Count == 0) report.warnings.Add("No animation tested.");
        } catch (Exception ex) { report.errors.Add(ex.ToString()); }
        report.status = report.errors.Count > 0 ? "FAIL" : report.warnings.Count > 0 ? "REVIEW" : "CHECKED";
        File.WriteAllText(Path.Combine(root, "result.json"), JsonUtility.ToJson(report, true));
        EditorApplication.Exit(report.errors.Count > 0 ? 1 : 0);
    }
}
