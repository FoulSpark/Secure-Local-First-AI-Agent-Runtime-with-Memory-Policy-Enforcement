import os

html_content = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Basic Calculator</title>
    <style>
        body {
            font-family: 'Arial', sans-serif;
            display: flex;
            justify-content: center;
            align-items: center;
            min-height: 100vh;
            background-color: #f0f0f0;
            margin: 0;
        }

        .calculator {
            border: 1px solid #ccc;
            border-radius: 8px;
            box-shadow: 0 0 20px rgba(0, 0, 0, 0.1);
            width: 300px;
            background-color: #fff;
            padding: 20px;
        }

        #display {
            width: calc(100% - 20px);
            height: 60px;
            background-color: #222;
            color: #fff;
            font-size: 2.5em;
            text-align: right;
            padding: 10px;
            margin-bottom: 20px;
            border-radius: 5px;
            overflow: hidden;
            white-space: nowrap;
            box-sizing: border-box;
        }

        .buttons {
            display: grid;
            grid-template-columns: repeat(4, 1fr);
            gap: 10px;
        }

        .button {
            width: 100%;
            height: 60px;
            font-size: 1.8em;
            border: none;
            border-radius: 5px;
            cursor: pointer;
            background-color: #e0e0e0;
            transition: background-color 0.2s ease;
        }

        .button:hover {
            background-color: #d0d0d0;
        }

        .button.operator {
            background-color: #f7923a;
            color: #fff;
        }

        .button.operator:hover {
            background-color: #e08132;
        }

        .button.equals {
            background-color: #4CAF50;
            color: #fff;
            grid-column: span 2;
        }

        .button.equals:hover {
            background-color: #45a049;
        }

        .button.clear {
            background-color: #f44336;
            color: #fff;
        }

        .button.clear:hover {
            background-color: #da362d;
        }
    </style>
</head>
<body>
    <div class="calculator">
        <div id="display">0</div>
        <div class="buttons">
            <button class="button clear" onclick="clearDisplay()">C</button>
            <button class="button operator" onclick="appendOperator('/')">/</button>
            <button class="button operator" onclick="appendOperator('*')">*</button>
            <button class="button operator" onclick="appendOperator('-')">-</button>

            <button class="button" onclick="appendNumber('7')">7</button>
            <button class="button" onclick="appendNumber('8')">8</button>
            <button class="button" onclick="appendNumber('9')">9</button>
            <button class="button operator" onclick="appendOperator('+')">+</button>

            <button class="button" onclick="appendNumber('4')">4</button>
            <button class="button" onclick="appendNumber('5')">5</button>
            <button class="button" onclick="appendNumber('6')">6</button>
            <button class="button" onclick="calculateResult()">=</button>

            <button class="button" onclick="appendNumber('1')">1</button>
            <button class="button" onclick="appendNumber('2')">2</button>
            <button class="button" onclick="appendNumber('3')">3</button>
            <button class="button" onclick="appendNumber('0')">0</button>

            <button class="button" onclick="appendDecimal('.')">.</button>
        </div>
    </div>

    <script>
        let display = document.getElementById('display');
        let currentInput = '0';
        let previousInput = '';
        let operator = null;
        let waitingForNewNumber = false;

        function updateDisplay() {
            display.textContent = currentInput;
        }

        function appendNumber(number) {
            if (currentInput === 'Error' || currentInput === 'Cannot divide by zero') {
                clearDisplay();
            }
            if (waitingForNewNumber) {
                currentInput = number;
                waitingForNewNumber = false;
            } else {
                if (currentInput === '0' && number !== '.') {
                    currentInput = number;
                } else {
                    currentInput += number;
                }
            }
            updateDisplay();
        }

        function appendDecimal(dot) {
            if (currentInput === 'Error' || currentInput === 'Cannot divide by zero') {
                clearDisplay();
            }
            if (waitingForNewNumber) {
                currentInput = '0.';
                waitingForNewNumber = false;
            } else if (!currentInput.includes(dot)) {
                currentInput += dot;
            }
            updateDisplay();
        }

        function appendOperator(nextOperator) {
            if (currentInput === 'Error' || currentInput === 'Cannot divide by zero') {
                clearDisplay();
                return;
            }

            if (operator && !waitingForNewNumber) {
                calculateResult();
            }

            previousInput = currentInput;
            operator = nextOperator;
            waitingForNewNumber = true;
            updateDisplay(); // Display current number before operator
        }

        function calculateResult() {
            if (!operator || waitingForNewNumber && operator) {
                // If no operator or waiting for a new number after an operator, do nothing
                // Or if user presses '=' twice, just keep the result
                if(waitingForNewNumber && previousInput !== '') {
                    currentInput = previousInput; // if '=' pressed after operator, just show previous number
                }
                waitingForNewNumber = false;
                operator = null; // Clear operator after calculation
                updateDisplay();
                return;
            }

            let result;
            const prev = parseFloat(previousInput);
            const current = parseFloat(currentInput);

            if (isNaN(prev) || isNaN(current)) {
                currentInput = 'Error';
                updateDisplay();
                return;
            }

            switch (operator) {
                case '+':
                    result = prev + current;
                    break;
                case '-':
                    result = prev - current;
                    break;
                case '*':
                    result = prev * current;
                    break;
                case '/':
                    if (current === 0) {
                        currentInput = 'Cannot divide by zero';
                        updateDisplay();
                        previousInput = '';
                        operator = null;
                        return;
                    }
                    result = prev / current;
                    break;
                default:
                    return;
            }
            currentInput = result.toString();
            operator = null;
            previousInput = '';
            waitingForNewNumber = true; // Prepare for new input or chain operation
            updateDisplay();
        }

        function clearDisplay() {
            currentInput = '0';
            previousInput = '';
            operator = null;
            waitingForNewNumber = false;
            updateDisplay();
        }

        // Initialize display
        updateDisplay();
    </script>
</body>
</html>
"""

output_dir = "workspace"
output_file = os.path.join(output_dir, "calculator.html")

os.makedirs(output_dir, exist_ok=True)

with open(output_file, "w") as f:
    f.write(html_content)

print(f"ARTIFACT: {output_file}")