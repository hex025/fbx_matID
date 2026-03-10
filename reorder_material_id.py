#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# reorder_material_id.py
#
# 使用 Autodesk FBX Python SDK 将 FBX 文件中每个节点的材质按材质名最后 N 位排序并导出新 FBX 文件。
#
# 用法:
#   python reorder_material_id.py [--last-n N] input.fbx output.fbx
#
# 例如:
#   python reorder_material_id.py --last-n 3 in.fbx out.fbx
#
# 说明:
# - 对场景中每个含有 mesh 的 node，按材质名的“最后 N 位字符”（不区分大小写）重新排列 node 上的材质列表。
# - 若材质名长度小于 N，则使用整个名称作为排序键。
# - 若排序键相同，则使用完整名称作为二级键以保证稳定性与确定性。
# - 同时会更新 mesh 的材质索引（elementMaterial 的索引数组），保证多边形到材质的映射仍然正确。
#
# 依赖:
# - Autodesk FBX SDK 的 Python 绑定 (模块名通常为 `fbx`)。请确保安装与您 Python 版本匹配的 FBX SDK。
#
import sys
import os
import argparse
import fbx

# 全局排序长度，默认为 3（可由命令行 --last-n 指定）
LAST_N = 3

def load_scene(manager, filepath):
    importer = fbx.FbxImporter.Create(manager, "Importer")
    ios = manager.GetIOSettings()
    if not importer.Initialize(filepath, -1, ios):
        raise RuntimeError("Failed to initialize FBX importer: %s" % importer.GetStatus().GetErrorString())
    scene = fbx.FbxScene.Create(manager, "Scene")
    if not importer.Import(scene):
        importer.Destroy()
        raise RuntimeError("Failed to import FBX scene.")
    importer.Destroy()
    return scene

def export_scene(manager, scene, outpath):
    exporter = fbx.FbxExporter.Create(manager, "Exporter")
    ios = manager.GetIOSettings()
    # 使用默认文件 format (-1)，让 FBX SDK 根据扩展名选择
    if not exporter.Initialize(outpath, -1, ios):
        raise RuntimeError("Failed to initialize FBX exporter: %s" % exporter.GetStatus().GetErrorString())
    ok = exporter.Export(scene)
    exporter.Destroy()
    if not ok:
        raise RuntimeError("Failed to export FBX scene.")

def _make_material_sort_key(last_n):
    # 返回一个可用于 sorted(..., key=...) 的函数，使用闭包捕获 last_n
    def _key(mat):
        name = (mat.GetName() or "")
        name_lower = name.lower()
        if last_n is None or last_n <= 0:
            # 使用完整名称
            suffix = name_lower
        else:
            if len(name_lower) >= last_n:
                suffix = name_lower[-last_n:]
            else:
                suffix = name_lower
        # 返回元组：先比较后缀，再比较完整名称，保证确定性
        return (suffix, name_lower)
    return _key

def reorder_materials_on_node(node, last_n):
    # 如果节点没有材质或只有一个材质，直接跳过
    mat_count = node.GetMaterialCount()
    if mat_count <= 1:
        return False  # 没有变化

    # 取得当前材质对象列表（按当前索引顺序）
    materials = [node.GetMaterial(i) for i in range(mat_count)]

    # 生成按材质名最后 N 位排序的新列表（稳定排序，不区分大小写）
    sort_key = _make_material_sort_key(last_n)
    sorted_materials = sorted(materials, key=sort_key)

    # 若排序后顺序与当前相同，则无需处理
    same = all(materials[i] is sorted_materials[i] for i in range(len(materials)))
    if same:
        return False

    # 构建旧索引 -> 新索引 映射（以对象身份为准）
    old_to_new = {}
    for old_idx, mat in enumerate(materials):
        try:
            new_idx = next(i for i, sm in enumerate(sorted_materials) if sm is mat)
        except StopIteration:
            # 如果某个材质没在 sorted_materials（理论上不会发生），保留原索引
            new_idx = old_idx
        old_to_new[old_idx] = new_idx

    # 如果节点有 mesh，更新 mesh 的 elementMaterial 索引数组
    mesh = node.GetMesh()
    if mesh:
        elem_mat = mesh.GetElementMaterial()
        if elem_mat:
            idx_array = elem_mat.GetIndexArray()
            # 遍历每个索引并替换为 new 索引
            for i in range(idx_array.GetCount()):
                old_index = idx_array.GetAt(i)
                # 如果索引指向的老材质已经在映射表中，则替换，否则保持不变
                if old_index in old_to_new:
                    idx_array.SetAt(i, old_to_new[old_index])
                else:
                    # 如果旧索引超出范围（异常情况），尝试安全处理
                    if 0 <= old_index < len(materials):
                        idx_array.SetAt(i, old_to_new.get(old_index, old_index))
                    else:
                        # 保持原值
                        pass

    # 现在移除 node 上的所有材质，然后按排序后顺序重新添加
    # 注意：RemoveMaterial 接受材质对象
    for mat in list(materials):
        try:
            node.RemoveMaterial(mat)
        except Exception:
            # 如果失败，忽略并继续（兼容性保护）
            pass

    for mat in sorted_materials:
        node.AddMaterial(mat)

    return True

def traverse_and_reorder(node, stats, last_n):
    # 处理当前节点
    changed = reorder_materials_on_node(node, last_n)
    if changed:
        stats['nodes_changed'] += 1
    stats['nodes_seen'] += 1

    # 递归处理子节点
    for i in range(node.GetChildCount()):
        traverse_and_reorder(node.GetChild(i), stats, last_n)

def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Reorder materials on each node of an FBX by the last N characters of the material name.")
    parser.add_argument("--last-n", type=int, default=3,
                        help="Use the last N characters of the material name as the primary sort key (default: 3). "
                             "If <= 0, the full name is used.")
    parser.add_argument("input", help="Input FBX file path")
    parser.add_argument("output", help="Output FBX file path")
    return parser.parse_args(argv[1:])

def main(argv):
    global LAST_N

    args = parse_args(argv)

    infile = args.input
    outfile = args.output
    LAST_N = args.last_n

    if not os.path.isfile(infile):
        print("Input file does not exist:", infile)
        return 2

    # 初始化 FBX SDK
    manager = fbx.FbxManager.Create()
    ios = fbx.FbxIOSettings.Create(manager, fbx.IOSROOT)
    manager.SetIOSettings(ios)

    try:
        scene = load_scene(manager, infile)
    except Exception as e:
        print("Error loading FBX:", e)
        manager.Destroy()
        return 3

    # 遍历根节点并处理
    root = scene.GetRootNode()
    stats = {'nodes_seen': 0, 'nodes_changed': 0}
    if root:
        traverse_and_reorder(root, stats, LAST_N)

    print("Processed nodes:", stats['nodes_seen'], "Nodes changed (materials reordered):", stats['nodes_changed'])

    # 导出
    try:
        export_scene(manager, scene, outfile)
    except Exception as e:
        print("Error exporting FBX:", e)
        manager.Destroy()
        return 4

    # 清理
    manager.Destroy()
    print("Exported reordered FBX to:", outfile)
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
