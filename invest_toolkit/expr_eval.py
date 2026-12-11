# -*- coding: utf-8 -*-
"""Safe AST evaluator for InVEST MODEL_SPEC expressions (Python 3.6 - 3.14 compatible)."""
import ast
import operator

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.BitAnd: lambda a, b: (bool(a) and bool(b)) if (isinstance(a, bool) or isinstance(b, bool)) else operator.and_(a, b),
    ast.BitOr: lambda a, b: (bool(a) or bool(b)) if (isinstance(a, bool) or isinstance(b, bool)) else operator.or_(a, b),
    ast.BitXor: operator.xor,
}

_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
}

_CMP_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}

_SAFE_BUILTINS = {
    "True": True,
    "False": False,
    "None": None,
    "bool": bool,
    "int": int,
    "float": float,
    "str": str,
    "len": len,
    "abs": abs,
    "min": min,
    "max": max,
    "all": all,
    "any": any,
}

# Python 3.6/3.7 AST legacy node compatibility
_AST_CONSTANT = getattr(ast, "Constant", None)
_AST_NUM = getattr(ast, "Num", None)
_AST_STR = getattr(ast, "Str", None)
_AST_BYTES = getattr(ast, "Bytes", None)
_AST_NAMECONSTANT = getattr(ast, "NameConstant", None)


def _eval_node(node, var_map):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, var_map)
    if _AST_CONSTANT is not None and isinstance(node, _AST_CONSTANT):
        return node.value
    if _AST_NUM is not None and isinstance(node, _AST_NUM):
        return node.n
    if _AST_STR is not None and isinstance(node, _AST_STR):
        return node.s
    if _AST_BYTES is not None and isinstance(node, _AST_BYTES):
        return node.s
    if _AST_NAMECONSTANT is not None and isinstance(node, _AST_NAMECONSTANT):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in var_map:
            return var_map[node.id]
        if node.id in _SAFE_BUILTINS:
            return _SAFE_BUILTINS[node.id]
        raise KeyError("Unknown identifier in expression: {0}".format(node.id))
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            val = True
            for v in node.values:
                val = _eval_node(v, var_map)
                if not val:
                    return val
            return val
        if isinstance(node.op, ast.Or):
            val = False
            for v in node.values:
                val = _eval_node(v, var_map)
                if val:
                    return val
            return val
        raise ValueError("Unsupported BoolOp: {0}".format(type(node.op).__name__))
    if isinstance(node, ast.UnaryOp):
        op_fn = _UNARY_OPS.get(type(node.op))
        if op_fn is None:
            raise ValueError("Unsupported UnaryOp: {0}".format(type(node.op).__name__))
        return op_fn(_eval_node(node.operand, var_map))
    if isinstance(node, ast.BinOp):
        op_fn = _BIN_OPS.get(type(node.op))
        if op_fn is None:
            raise ValueError("Unsupported BinOp: {0}".format(type(node.op).__name__))
        return op_fn(_eval_node(node.left, var_map), _eval_node(node.right, var_map))
    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, var_map)
        for op, comparator in zip(node.ops, node.comparators):
            right = _eval_node(comparator, var_map)
            op_fn = _CMP_OPS.get(type(op))
            if op_fn is None:
                raise ValueError("Unsupported Compare op: {0}".format(type(op).__name__))
            if not op_fn(left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.IfExp):
        cond = _eval_node(node.test, var_map)
        return _eval_node(node.body if cond else node.orelse, var_map)
    if isinstance(node, ast.Tuple):
        return tuple(_eval_node(e, var_map) for e in node.elts)
    if isinstance(node, ast.List):
        return [_eval_node(e, var_map) for e in node.elts]
    if isinstance(node, ast.Set):
        return {_eval_node(e, var_map) for e in node.elts}
    if isinstance(node, ast.Dict):
        return {
            _eval_node(k, var_map): _eval_node(v, var_map)
            for k, v in zip(node.keys, node.values)
        }
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name) and node.func.id in _SAFE_BUILTINS:
            fn = _SAFE_BUILTINS[node.func.id]
            if callable(fn) and not node.keywords:
                args = [_eval_node(a, var_map) for a in node.args]
                return fn(*args)
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr in ("is_integer", "strip", "lower", "upper")
            and not node.keywords
        ):
            target = _eval_node(node.func.value, var_map)
            args = [_eval_node(a, var_map) for a in node.args]
            return getattr(target, node.func.attr)(*args)
        raise ValueError("Unsupported function call in expression")
    raise ValueError("Unsupported AST node: {0}".format(type(node).__name__))


def evaluate_expression(expression, var_map):
    """Evaluate a Python expression safely using AST."""
    tree = ast.parse(str(expression).strip(), mode="eval")
    return _eval_node(tree, var_map or {})


def eval_condition(expr_or_bool, var_map, default=True):
    """Evaluate a MODEL_SPEC required/allowed flag or expression string."""
    if isinstance(expr_or_bool, bool):
        return expr_or_bool
    if expr_or_bool is None:
        return default
    if isinstance(expr_or_bool, str):
        stripped = expr_or_bool.strip()
        if not stripped:
            return default
        try:
            return bool(evaluate_expression(stripped, var_map))
        except Exception:
            return default
    return bool(expr_or_bool)


def eval_numeric_expr(expr, value):
    """Evaluate a NumberInput expression constraint (variable name: value)."""
    if not expr or not isinstance(expr, str):
        return True
    try:
        return bool(evaluate_expression(expr, {"value": value}))
    except Exception:
        return True
