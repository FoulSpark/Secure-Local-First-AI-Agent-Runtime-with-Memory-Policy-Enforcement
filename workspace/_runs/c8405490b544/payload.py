import os

html_content = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Calculator</title>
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
            box-shadow: 0 4px 8px rgba(0, 0, 0, 0.1);
            background-color: #fff;
            padding: 20px;
            width: 320px;
            box-sizing: border-box;
        }
        .display {
            width: 100%;
            height: 60px;
            background-color: #222;
            color: #fff;
            font-size: 2.5em;
            text-align: right;
            padding: 10px;
            box-sizing: border-box;
            border-radius: 5px;
            margin-bottom: 15px;
            overflow: hidden;
            white-space: nowrap;
        }
        .buttons {
            display: grid;
            grid-template-columns: repeat(4, 1fr);
            gap: 10px;
        }
        .button {
            width: 100%;
            padding: 20px;
            font-size: 1.5em;
            border: none;
            border-radius: 5px;
            cursor: pointer;
            background-color: #e0e0e0;
            transition: background-color 0.2s;
            box-sizing: border-box;
        }
        .button:hover {
            background-color: #d4d4d4;
        }
        .button.operator {
            background-color: #f39c12;
            color: #fff;
        }
        .button.operator:hover {
            background-color: #e67e22;
        }
        .button.equals {
            background-color: #2ecc71;
            color: #fff;
        }
        .button.equals:hover {
            background-color: #27ae60;
        }
        .button.clear {
            background-color: #e74c3c;
            color: #fff;
        }
        .button.clear:hover {
            background-color: #c0392b;
        }
    </style>
</head>
<body>
    <div class="calculator">
        <div class="display" id="display">0</div>
        <div class="buttons">
            <button class="button clear" onclick="clearDisplay()">C</button>
            <button class="button operator" onclick="appendOperation('/')">/</button>
            <button class="button operator" onclick="appendOperation('*')">*</button>
            <button class="button operator" onclick="appendOperation('-')">-</button>

            <button class="button" onclick="appendNumber('7')">7</button>
            <button class="button" onclick="appendNumber('8')">8</button>
            <button class="button" onclick="appendNumber('9')">9</button>
            <button class="button operator" onclick="appendOperation('+')">+</button>

            <button class="button" onclick="appendNumber('4')">4</button>
            <button class="button" onclick="appendNumber('5')">5</button>
            <button class="button" onclick="appendNumber('6')">6</button>
            <button class="button equals" onclick="calculateResult()">=</button>

            <button class="button" onclick="appendNumber('1')">1</button>
            <button class="button" onclick="appendNumber('2')">2</button>
            <button class="button" onclick="appendNumber('3')">3</button>
            
            <button class="button" onclick="appendNumber('0')">0</button>
            <button class="button" onclick="appendNumber('.')">.</button>
            
        </div>
    </div>

    <script>
        let currentInput = '0';
        let previousInput = '';
        let operation = null;
        const display = document.getElementById('display');

        function updateDisplay() {
            display.textContent = currentInput;
        }

        function clearDisplay() {
            currentInput = '0';
            previousInput = '';
            operation = null;
            updateDisplay();
        }

        function appendNumber(number) {
            if (currentInput === '0' || currentInput === 'Error') {
                currentInput = number;
            } else if (number === '.' && currentInput.includes('.')) {
                return; // Prevent multiple decimal points
            } else {
                currentInput += number;
            }
            updateDisplay();
        }

        function appendOperation(op) {
            if (currentInput === 'Error') {
                return; // Do nothing if in error state
            }
            if (previousInput !== '' && operation !== null) {
                calculateResult(); // Calculate previous operation if one exists
            }
            previousInput = currentInput;
            operation = op;
            currentInput = '0'; // Reset currentInput for the next number
            updateDisplay(); // Optionally show previousInput or clear for new input
        }

        function calculateResult() {
            if (operation === null || previousInput === '') {
                return; // Nothing to calculate
            }

            let result;
            const prev = parseFloat(previousInput);
            const current = parseFloat(currentInput);

            if (isNaN(prev) || isNaN(current)) {
                currentInput = 'Error';
                updateDisplay();
                return;
            }

            switch (operation) {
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
                        currentInput = 'Error: Div by zero';
                        updateDisplay();
                        previousInput = '';
                        operation = null;
                        return;
                    }
                    result = prev / current;
                    break;
                default:
                    return;
            }
            
            currentInput = result.toString();
            previousInput = '';
            operation = null;
            updateDisplay();
        }

        // Initial display update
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