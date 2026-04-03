class Calculator:
    def __init__(self):
        self.clear()

    def clear(self):
        self.display_value = "0"
        self.first_operand = None
        self.current_operator = None
        self.waiting_for_second_operand = False
        self.error_state = False

    def append_digit(self, digit):
        if self.error_state:
            self.clear() # Clear error state on new input
        
        if self.waiting_for_second_operand:
            self.display_value = digit
            self.waiting_for_second_operand = False
        else:
            if self.display_value == "0" and digit != ".":
                self.display_value = digit
            else:
                self.display_value += digit

    def append_decimal(self):
        if self.error_state:
            self.clear()
        
        if self.waiting_for_second_operand:
            self.display_value = "0."
            self.waiting_for_second_operand = False
        elif "." not in self.display_value:
            self.display_value += "."

    def set_operator(self, op):
        if self.error_state:
            self.clear() # Allow setting operator after error, effectively clearing prev error

        if self.first_operand is not None and not self.waiting_for_second_operand:
            # Chaining operations like '5 + 3 - 2'
            self.calculate()
            if self.error_state: # If chained calculation resulted in error, stop
                return

        try:
            self.first_operand = float(self.display_value)
            self.current_operator = op
            self.waiting_for_second_operand = True
        except ValueError:
            # This should generally not happen if display_value is well-controlled
            pass

    def calculate(self):
        if self.first_operand is None or self.current_operator is None:
            return

        try:
            second_operand = float(self.display_value)
            result = 0.0
            
            if self.current_operator == '+':
                result = self.first_operand + second_operand
            elif self.current_operator == '-':
                result = self.first_operand - second_operand
            elif self.current_operator == '*':
                result = self.first_operand * second_operand
            elif self.current_operator == '/':
                if second_operand == 0:
                    self.display_value = "Error: Division by zero"
                    self.error_state = True
                    self.first_operand = None
                    self.current_operator = None
                    self.waiting_for_second_operand = False
                    return
                result = self.first_operand / second_operand
            
            # Formatting logic: If any operand was effectively a float, or the result itself is not a whole number,
            # display as a float. Otherwise, display as an integer.
            if (result % 1 != 0) or (self.first_operand % 1 != 0) or (second_operand % 1 != 0):
                self.display_value = str(result)
            else:
                self.display_value = str(int(result))
            
            self.first_operand = float(result)
            self.current_operator = None
            self.waiting_for_second_operand = True
            self.error_state = False

        except ValueError:
            self.display_value = "Error"
            self.error_state = True
            self.first_operand = None
            self.current_operator = None
            self.waiting_for_second_operand = False


if __name__ == "__main__":
    calculator = Calculator()

    # AC: Entering "5 + 3 =" correctly displays "8".
    print("--- Test: 5 + 3 = ---")
    calculator.clear()
    print(f"Clear -> Display: {calculator.display_value}")
    calculator.append_digit('5')
    print(f"Input: 5 -> Display: {calculator.display_value}")
    calculator.set_operator('+')
    print(f"Operator: + -> Display: {calculator.display_value}")
    calculator.append_digit('3')
    print(f"Input: 3 -> Display: {calculator.display_value}")
    calculator.calculate()
    print(f"Equals: = -> Display: {calculator.display_value}") # Expected: 8

    # AC: Entering "10 - 4 =" correctly displays "6".
    print("\n--- Test: 10 - 4 = ---")
    calculator.clear()
    print(f"Clear -> Display: {calculator.display_value}")
    calculator.append_digit('1')
    calculator.append_digit('0')
    print(f"Input: 10 -> Display: {calculator.display_value}")
    calculator.set_operator('-')
    print(f"Operator: - -> Display: {calculator.display_value}")
    calculator.append_digit('4')
    print(f"Input: 4 -> Display: {calculator.display_value}")
    calculator.calculate()
    print(f"Equals: = -> Display: {calculator.display_value}") # Expected: 6

    # AC: Entering "2 * 6 =" correctly displays "12".
    print("\n--- Test: 2 * 6 = ---")
    calculator.clear()
    print(f"Clear -> Display: {calculator.display_value}")
    calculator.append_digit('2')
    print(f"Input: 2 -> Display: {calculator.display_value}")
    calculator.set_operator('*')
    print(f"Operator: * -> Display: {calculator.display_value}")
    calculator.append_digit('6')
    print(f"Input: 6 -> Display: {calculator.display_value}")
    calculator.calculate()
    print(f"Equals: = -> Display: {calculator.display_value}") # Expected: 12

    # AC: Entering "15 / 3 =" correctly displays "5".
    print("\n--- Test: 15 / 3 = ---")
    calculator.clear()
    print(f"Clear -> Display: {calculator.display_value}")
    calculator.append_digit('1')
    calculator.append_digit('5')
    print(f"Input: 15 -> Display: {calculator.display_value}")
    calculator.set_operator('/')
    print(f"Operator: / -> Display: {calculator.display_value}")
    calculator.append_digit('3')
    print(f"Input: 3 -> Display: {calculator.display_value}")
    calculator.calculate()
    print(f"Equals: = -> Display: {calculator.display_value}") # Expected: 5

    # AC: Entering "7.5 + 2.5 =" correctly displays "10.0".
    print("\n--- Test: 7.5 + 2.5 = ---")
    calculator.clear()
    print(f"Clear -> Display: {calculator.display_value}")
    calculator.append_digit('7')
    calculator.append_decimal()
    calculator.append_digit('5')
    print(f"Input: 7.5 -> Display: {calculator.display_value}")
    calculator.set_operator('+')
    print(f"Operator: + -> Display: {calculator.display_value}")
    calculator.append_digit('2')
    calculator.append_decimal()
    calculator.append_digit('5')
    print(f"Input: 2.5 -> Display: {calculator.display_value}")
    calculator.calculate()
    print(f"Equals: = -> Display: {calculator.display_value}") # Expected: 10.0

    # AC: Entering "10 / 0 =" displays an error message (e.g., "Error: Division by zero")
    # and allows further operations after clearing.
    print("\n--- Test: 10 / 0 = (Error) ---")
    calculator.clear()
    print(f"Clear -> Display: {calculator.display_value}")
    calculator.append_digit('1')
    calculator.append_digit('0')
    print(f"Input: 10 -> Display: {calculator.display_value}")
    calculator.set_operator('/')
    print(f"Operator: / -> Display: {calculator.display_value}")
    calculator.append_digit('0')
    print(f"Input: 0 -> Display: {calculator.display_value}")
    calculator.calculate()
    print(f"Equals: = -> Display: {calculator.display_value}") # Expected: Error: Division by zero
    print(f"Error state after op: {calculator.error_state}")

    print("\n--- Test: After error, clear and new op (1 + 1 =) ---")
    calculator.clear()
    print(f"Clear -> Display: {calculator.display_value}")
    print(f"Error state after clear: {calculator.error_state}")
    calculator.append_digit('1')
    print(f"Input: 1 -> Display: {calculator.display_value}")
    calculator.set_operator('+')
    print(f"Operator: + -> Display: {calculator.display_value}")
    calculator.append_digit('1')
    print(f"Input: 1 -> Display: {calculator.display_value}")
    calculator.calculate()
    print(f"Equals: = -> Display: {calculator.display_value}") # Expected: 2

    # AC: Entering "5 + 3 - 2 =" correctly displays "6".
    print("\n--- Test: 5 + 3 - 2 = ---")
    calculator.clear()
    print(f"Clear -> Display: {calculator.display_value}")
    calculator.append_digit('5')
    print(f"Input: 5 -> Display: {calculator.display_value}")
    calculator.set_operator('+')
    print(f"Operator: + -> Display: {calculator.display_value}") # Display should remain 5, pending 2nd operand
    calculator.append_digit('3')
    print(f"Input: 3 -> Display: {calculator.display_value}") # Display should be 3
    calculator.set_operator('-') # This should calculate 5+3=8, then set 8 as first_operand for '-'
    print(f"Operator: - -> Display: {calculator.display_value}") # Display should be 8 (result of 5+3)
    calculator.append_digit('2')
    print(f"Input: 2 -> Display: {calculator.display_value}") # Display should be 2
    calculator.calculate()
    print(f"Equals: = -> Display: {calculator.display_value}") # Expected: 6

    # AC: Entering "2.5 * 4 =" correctly displays "10.0".
    print("\n--- Test: 2.5 * 4 = ---")
    calculator.clear()
    print(f"Clear -> Display: {calculator.display_value}")
    calculator.append_digit('2')
    calculator.append_decimal()
    calculator.append_digit('5')
    print(f"Input: 2.5 -> Display: {calculator.display_value}")
    calculator.set_operator('*')
    print(f"Operator: * -> Display: {calculator.display_value}")
    calculator.append_digit('4')
    print(f"Input: 4 -> Display: {calculator.display_value}")
    calculator.calculate()
    print(f"Equals: = -> Display: {calculator.display_value}") # Expected: 10.0