# SPDX-License-Identifier: GPL-3.0-or-later
"""Đếm node chạy GPU trong một node tree, dựa trên bảng sinh từ kết quả kiểm thử của bản vá."""

import json
import os

_table = None


def table():
    """{bl_idname: {"device": "GPU" | "CPU" | "NONE", "note": str, "fields": bool}}

    "fields" nghĩa là node chạy trên CPU nhưng các trường nối vào nó được tính trên GPU.
    """
    global _table
    if _table is None:
        path = os.path.join(os.path.dirname(__file__), "node_support.json")
        try:
            with open(path, encoding="utf-8") as file:
                _table = json.load(file)
        except OSError:
            _table = {}
    return _table


def describe(node):
    """Trả về (nơi chạy, icon, ghi chú) của một node."""
    info = table().get(node.bl_idname)
    if info is None:
        return "Chưa có trong bảng thống kê", 'QUESTION', ""
    if info["device"] == 'GPU':
        return "Tính trên GPU", 'CHECKMARK', info["note"]
    if info["device"] == 'NONE':
        return "Không có phép tính", 'REMOVE', info["note"]
    if info.get("fields"):
        return "CPU, đầu vào tính trên GPU", 'CHECKMARK', info["note"]
    return "Chạy trên CPU", 'X', info["note"]


def _collect(tree, counts, cpu_nodes, visited):
    if tree is None or tree in visited:
        return
    visited.add(tree)
    for node in tree.nodes:
        if node.mute:
            continue
        info = table().get(node.bl_idname)
        device = info["device"] if info else 'CPU'
        if device == 'CPU' and info and info.get("fields"):
            device = 'FIELDS'
        if getattr(node, "node_tree", None) is not None:
            _collect(node.node_tree, counts, cpu_nodes, visited)
            continue
        counts[device] = counts.get(device, 0) + 1
        if device == 'CPU':
            name = node.bl_label or node.bl_idname
            cpu_nodes[name] = cpu_nodes.get(name, 0) + 1


def count_nodes(tree):
    """Trả về ({"GPU", "FIELDS", "CPU", "NONE": số node}, {tên node CPU: số lần dùng}).

    Tính cả node group lồng nhau.
    """
    counts = {"GPU": 0, "FIELDS": 0, "CPU": 0, "NONE": 0}
    cpu_nodes = {}
    _collect(tree, counts, cpu_nodes, set())
    return counts, cpu_nodes
