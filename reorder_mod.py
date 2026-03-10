#!/usr/bin/env python3
"""
reorder_mod.py

使用 Autodesk FBX Python SDK 将 FBX 文件中同一父节点下的子模型（节点）按名称重新排序，
不改变父子层级结构，仅改变同级节点的顺序（即不改变父节点关系或节点的属性/变换/动画数据）。

新增功能：
- 增加按字符串末尾 N 位排序的选项 --last-n N（例如 --last-n 3 表示按后三位排序）。
  当指定 --last-n 时，会先从名称取末 N 位子串，再根据是否启用自然排序决定使用 natural_key 还是 simple_key。
  如果未指定 --last-n，则保持原有行为（默认自然排序；可用 --no-natural 切换为字典序）。

用法:
    python reorder_mod.py input.fbx output.fbx [--last-n N] [--no-natural] [--case-sensitive] [--only-models]

选项:
    --last-n N         按名称的末 N 位进行排序（N 为正整数），例如 --last-n 3 表示按后三位排序
    --no-natural       使用简单的字典序而不是自然数排序 (默认是自然排序)
    --case-sensitive   区分大小写排序 (默认不区分大小写)
    --only-models      只对包含几何体的节点（如 Mesh）进行重排序；否则重排序所有节点
"""

import sys
import argparse
import re

try:
    from fbx import (
        FbxManager,
        FbxScene,
        FbxImporter,
        FbxExporter,
        FbxIOSettings,
        FbxNodeAttribute,
        IOSROOT,
    )
except Exception as e:
    print("无法导入 FBX SDK。请确保已安装 Autodesk FBX Python SDK，并在正确的 Python 环境中运行。")
    print("错误:", e)
    sys.exit(2)


def natural_key(s, case_sensitive=False):
    """自然排序键：把字符串中的数字按照整数排序，其余部分按字符串比较"""
    if not case_sensitive:
        s = s.lower()
    parts = re.split(r'(\d+)', s)
    key = []
    for p in parts:
        # 将字符串的数字部分转换为整数，其余部分保持字符串形式
        if p.isdigit():
            key.append(int(p))
        else:
            key.append(p)
    return key


def simple_key(s, case_sensitive=False):
    return s if case_sensitive else s.lower()


def is_geometry_node(node):
    """
    判断节点是否是“模型节点/几何节点”：
    如果节点有属性并且属性类型是 Mesh / Nurbs / Patch / SubDiv 等中的一种，则视为模型节点。
    """
    attr = node.GetNodeAttribute()
    if not attr:
        return False
    t = attr.GetAttributeType()
    geom_types = (
        FbxNodeAttribute.eMesh,
        FbxNodeAttribute.eNurbs,
        FbxNodeAttribute.ePatch,
        FbxNodeAttribute.eSubDiv,
    )
    return t in geom_types


def reorder_children_of_node(node, key_func, only_models=False, stats=None):
    """
    对 node 的直接子节点按 key_func(node.GetName()) 排序（不递归地修改层级），
    若 only_models=True 则仅对被判定为几何体的子节点进行排序（但仍保留其他子节点的位置）。
    Returns: 子节点顺序发生变化的父节点数量
    """
    changed_parents = 0
    # 获取传入fbx节点的所有子节点
    original_children = [node.GetChild(i) for i in range(node.GetChildCount())]
    if not original_children:
        return 0
    # 根据only_models参数决定排序逻辑
    if only_models:
        # 获取排序前的geometry节点的索引
        geom_indices = [i for i, c in enumerate(original_children) if is_geometry_node(c)]
        if not geom_indices:
            return 0
        geom_nodes = [original_children[i] for i in geom_indices]
        sorted_geom = sorted(geom_nodes, key=lambda n: key_func(n.GetName()))

        # 构建排序后的子节点列表
        if [n.GetName() for n in geom_nodes] == [n.GetName() for n in sorted_geom]:        # 如果排序后顺序与当前相同，则无需处理
            return 0
        new_children = list(original_children)
        for idx, node_sorted in zip(geom_indices, sorted_geom): # 打包为元组的列表
            new_children[idx] = node_sorted
    else:
        sorted_children = sorted(original_children, key=lambda n: key_func(n.GetName()))
        if [c.GetName() for c in original_children] == [c.GetName() for c in sorted_children]:
            return 0
        new_children = sorted_children

    # 删除排序前的子节点，并添加排序后的子节点
    for child in original_children:
        node.RemoveChild(child)
    for child in new_children:
        node.AddChild(child)

    if stats is not None:
        stats['reordered_parents'] += 1
        # count number of children that were repositioned (when only_models, count the number of geometry slots;
        # otherwise count all children)
        if only_models:
            stats['reordered_children'] += len([c for c in new_children if is_geometry_node(c)])
        else:
            stats['reordered_children'] += len(new_children)

    return 1


def traverse_and_reorder(root_node, key_func, only_models=False):
    """
    广度/深度优先遍历场景，从 root_node 开始，对每个节点的直接子节点进行重排序。
    """
    if root_node is None:
        return {'reordered_parents': 0, 'reordered_children': 0}
    stats = {'reordered_parents': 0, 'reordered_children': 0}
    stack = [root_node]
    while stack:
        node = stack.pop()
        reorder_children_of_node(node, key_func, only_models=only_models, stats=stats)
        for i in range(node.GetChildCount()):
            stack.append(node.GetChild(i))
    return stats


def load_scene(manager, filepath):
    ios = FbxIOSettings.Create(manager, IOSROOT)
    manager.SetIOSettings(ios)

    scene = FbxScene.Create(manager, "Scene")
    importer = FbxImporter.Create(manager, "")

    ok = importer.Initialize(filepath, -1, manager.GetIOSettings())
    if not ok:
        err = importer.GetStatus().GetErrorString()
        raise RuntimeError(f"无法初始化 FBX 导入器: {err}")

    importer.Import(scene)
    importer.Destroy()
    return scene


def save_scene(manager, scene, outpath):
    exporter = FbxExporter.Create(manager, "")
    ok = exporter.Initialize(outpath, -1, manager.GetIOSettings())
    if not ok:
        err = exporter.GetStatus().GetErrorString()
        raise RuntimeError(f"无法初始化 FBX 导出器: {err}")
    exporter.Export(scene)
    exporter.Destroy()


def main():
    parser = argparse.ArgumentParser(description="按名称重新排序 FBX 文件中同级模型节点的顺序（不改变层级结构）")
    parser.add_argument("input", help="输入 FBX 文件路径")
    parser.add_argument("output", help="输出 FBX 文件路径")
    parser.add_argument("--last-n", type=int, default=0,
                        help="按名称末 N 位进行排序（N 为正整数），例如 --last-n 3 表示按后三位排序；优先级高于 --no-natural")
    parser.add_argument("--no-natural", action="store_true", help="禁用自然排序，使用简单字典序")
    parser.add_argument("--case-sensitive", action="store_true", help="区分大小写排序（默认不区分）")
    parser.add_argument("--only-models", action="store_true", help="只对包含几何体的节点进行重排序")
    args = parser.parse_args()
    # last_n参数检查
    if args.last_n < 0:
        print("参数 --last-n 必须为非负整数。")
        sys.exit(2)

    # 载入场景
    manager = FbxManager.Create()   # 初始化 FBX SDK 管理器
    try:
        scene = load_scene(manager, args.input)
    except Exception as e:
        print("加载 FBX 场景失败:", e)
        manager.Destroy()
        sys.exit(3)

    # 构造 key 函数
    # 如果指定了 --last-n (>0)，则先取末 N 位子串，再根据是否启用自然排序选择 natural_key 或 simple_key；
    # 否则按原来逻辑（默认 natural_key，除非 --no-natural）
    if args.last_n > 0:
        n = args.last_n

        def last_n_substr(s):
            return s[-n:] if len(s) >= n else s

        if args.no_natural:
            key_func = lambda s: simple_key(last_n_substr(s), case_sensitive=args.case_sensitive)
        else:
            key_func = lambda s: natural_key(last_n_substr(s), case_sensitive=args.case_sensitive)
    else:
        if args.no_natural:
            key_func = lambda s: simple_key(s, case_sensitive=args.case_sensitive)
        else:
            key_func = lambda s: natural_key(s, case_sensitive=args.case_sensitive)

    # 遍历场景并重排序
    root = scene.GetRootNode()
    if root is None:
        print("场景为空或无法获取根节点。")
        manager.Destroy()
        sys.exit(4)
    stats = traverse_and_reorder(root, key_func, only_models=args.only_models)

    # 保存场景
    try:
        save_scene(manager, scene, args.output)
    except Exception as e:
        print("保存 FBX 场景失败:", e)
        manager.Destroy()
        sys.exit(5)

    print("已完成。")
    print(f"父级节点中被调整顺序的数量: {stats['reordered_parents']}")
    print(f"被重新排列的子节点总数: {stats['reordered_children']}")
    print("提示: 脚本只改变了节点在其父节点下的顺序；不会修改节点的父子关系、变换、动画或几何数据。")
    # 清理实例化的 FBX SDK 管理器
    manager.Destroy()


if __name__ == "__main__":
    main()