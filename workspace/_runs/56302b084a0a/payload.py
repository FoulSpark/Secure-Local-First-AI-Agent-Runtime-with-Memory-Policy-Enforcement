import math

def calculate(expression_string: str):
    try:
        safe_globals = {
            '__builtins__': {
                'abs': abs,
                'pow': pow,
                'round': round,
                'int': int,
                'float': float,
                'min': min,
                'max': max,
            },
            'math': {
                'sqrt': math.sqrt,
                'sin': math.sin,
                'cos': math.cos,
                'tan': math.tan,
                'log': math.log,
                'exp': math.exp,
                'pi': math.pi,
                'e': math.e,
                'degrees': math.degrees,
                'radians': math.radians,
                'ceil': math.ceil,
                'floor': math.floor,
            }
        }
        safe_globals.update(safe_globals['math'])

        return eval(expression_string, safe_globals, {})
    except ZeroDivisionError:
        return "Error: Division by zero"
    except (SyntaxError, NameError, TypeError) as e:
        return f"Error: Invalid expression or unknown function/variable - {e}"
    except Exception as e:
        return f"Error: An unexpected error occurred - {e}"

print("--- Simple Calculator Demo (Non-Interactive) ---")
print(f"2 + 2 = {calculate('2 + 2')}")
print(f"10 * 5 - 3 = {calculate('10 * 5 - 3')}")
print(f"(7 + 3) / 2 = {calculate('(7 + 3) / 2')}")
print(f"15 % 4 = {calculate('15 % 4')}")
print(f"2 ** 3 = {calculate('2 ** 3')}")
print(f"sqrt(16) = {calculate('sqrt(16)')}")
print(f"sin(pi / 2) = {calculate('sin(pi / 2)')}")
print(f"log(e) = {calculate('log(e)')}")
print(f"100 / 0 = {calculate('100 / 0')}")
print(f"pow(2, 4) = {calculate('pow(2, 4)')}")
print(f"abs(-5) = {calculate('abs(-5)')}")
print(f"round(3.14159, 2) = {calculate('round(3.14159, 2)')}")
print(f"ceil(4.2) = {calculate('ceil(4.2)')}")
print(f"floor(4.8) = {calculate('floor(4.8)')}")
print(f"max(1, 5, 2) = {calculate('max(1, 5, 2)')}")
print(f"invalid expression = {calculate('invalid expression')}")
print(f"import os = {calculate('import os')}")
print(f"__import__('os') = {calculate('__import__(\"os\")')}")
print("------------------------------------------------")