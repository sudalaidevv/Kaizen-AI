"""Local utility tools used by KAIZEN."""

import ast
import operator
import os
import platform
import re
import shutil
from datetime import datetime, timedelta, timezone

try:
    import psutil
except ImportError:
    psutil = None


SAFE_OPERATORS = {
    ast.Add: operator.add, ast.Sub: operator.sub,
    ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
    ast.Pow: operator.pow, ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def safe_calculate(expression):
    tree = ast.parse(expression.replace("^", "**"), mode="eval")

    def evaluate(node):
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.BinOp):
            kind = type(node.op)
            if kind not in SAFE_OPERATORS:
                raise ValueError("Invalid operator")
            left, right = evaluate(node.left), evaluate(node.right)
            if kind is ast.Pow and abs(right) > 100:
                raise ValueError("Power too large")
            result = SAFE_OPERATORS[kind](left, right)
            if abs(result) > 1e100:
                raise ValueError("Result too large")
            return result
        if isinstance(node, ast.UnaryOp) and type(node.op) in SAFE_OPERATORS:
            return SAFE_OPERATORS[type(node.op)](evaluate(node.operand))
        raise ValueError("Invalid calculation")

    return evaluate(tree)


def calculator_tool(message):
    expression = re.sub(r"^(calculate|calc|solve)\s+", "", message.strip(), flags=re.I)
    expression = re.sub(r"[?.!]+$", "", expression).strip()
    return str(safe_calculate(expression))


def datetime_tool():
    india_timezone = timezone(timedelta(hours=5, minutes=30))
    now = datetime.now(india_timezone)
    return {
        "date": now.strftime("%d-%m-%Y"),
        "time": now.strftime("%I:%M:%S %p"),
        "day": now.strftime("%A"),
        "timezone": "Asia/Kolkata",
    }


def system_info():
    information = {
        "operating_system": platform.system(),
        "os_version": platform.version(),
        "computer": platform.node(),
        "processor": platform.processor(),
        "python_version": platform.python_version(),
    }
    if psutil:
        memory = psutil.virtual_memory()
        information.update({
            "ram_total_gb": round(memory.total / (1024 ** 3), 2),
            "ram_used_percent": memory.percent,
            "cpu_usage_percent": psutil.cpu_percent(interval=0.1),
        })
        disk = shutil.disk_usage(os.path.abspath(os.sep))
        information["disk_free_gb"] = round(disk.free / (1024 ** 3), 2)
    return information
