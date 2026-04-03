def calculate(num1, operator, num2):
    if operator == '+':
        return num1 + num2
    elif operator == '-':
        return num1 - num2
    elif operator == '*':
        return num1 * num2
    elif operator == '/':
        if num2 == 0:
            return "Error: Division by zero"
        return num1 / num2
    else:
        return "Error: Invalid operator"

# Demonstrate a calculation and print the result
# This serves as the "working UI/UX" given environment constraints
result1 = calculate(10, '+', 5)
print(f"10 + 5 = {result1}")

result2 = calculate(15, '-', 7)
print(f"15 - 7 = {result2}")

result3 = calculate(4, '*', 6)
print(f"4 * 6 = {result3}")

result4 = calculate(20, '/', 4)
print(f"20 / 4 = {result4}")

result5 = calculate(10, '/', 0)
print(f"10 / 0 = {result5}")

result6 = calculate(5, '^', 2)
print(f"5 ^ 2 = {result6}")