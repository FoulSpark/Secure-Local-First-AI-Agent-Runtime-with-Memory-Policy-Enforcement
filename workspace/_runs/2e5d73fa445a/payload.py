<!DOCTYPE html>
<html>
<head>
    <title>Simple Calculator</title>
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
        body {
            font-family: 'Arial', sans-serif;
            display: flex;
            justify-content: center;
            align-items: center;
            min-height: 100vh;
            margin: 0;
            background-color: #f4f4f4;
            flex-direction: column;
        }

        .calculator {
            border: 1px solid #ccc;
            border-radius: 8px;
            box-shadow: 0 0 15px rgba(0, 0, 0, 0.2);
            width: 300px;
            background-color: #333;
            padding: 15px;
            box-sizing: border-box;
        }

        #display {
            width: 100%;
            height: 60px;
            background-color: #222;
            color: #eee;
            border: none;
            border-radius: 5px;
            margin-bottom: 15px;
            font-size: 2.5em;
            text-align: right;
            padding: 10px;
            box-sizing: border-box;
            outline: none;
        }

        .buttons {
            display: grid;
            grid-template-columns: repeat(4, 1fr);
            gap: 10px;
        }

        button {
            width: 100%;
            height: 60px;
            font-size: 1.8em;
            border: none;
            border-radius: 5px;
            cursor: pointer;
            background-color: #555;
            color: #fff;
            transition: background-color 0.2s ease;
            outline: none;
        }

        button:hover {
            background-color: #777;
        }

        .operator, #equals {
            background-color: #f1a33c;
        }

        .operator:hover, #equals:hover {
            background-color: #e09430;
        }

        #clear {
            background-color: #d9534f;
        }

        #clear:hover {
            background-color: #c9302c;
        }

        /* Style for 0 button to span two columns */
        .button-zero {
            grid-column: span 2;
        }
    </style>
</head>
<body>
    <div class="calculator">
        <input type="text" id="display" readonly value="0">
        <div class="buttons">
            <button id="clear" class="button-clear">C</button>
            <button class="operator">/</button>
            <button class="operator">*</button>
            <button class="number">7</button>
            <button class="number">8</button>
            <button class="number">9</button>
            <button class="operator">-</button>
            <button class="number">4</button>
            <button class="number">5</button>
            <button class="number">6</button>
            <button class="operator">+</button>
            <button class="number">1</button>
            <button class="number">2</button>
            <button class="number">3</button>
            <button id="equals" class="button-equals">=</button>
            <button class="number button-zero">0</button>
            <button id="decimal" class="button-decimal">.</button>
        </div>
    </div>

    <script>
        let display = document.getElementById('display');
        let currentInput = '0';
        let previousInput = '';
        let operator = null;
        let awaitingNextNumber = false;

        function updateDisplay() {
            display.value = currentInput;
        }

        function clearAll() {
            currentInput = '0';
            previousInput = '';
            operator = null;
            awaitingNextNumber = false;
            updateDisplay();
        }

        function inputNumber(number) {
            if (awaitingNextNumber) {
                currentInput = number;
                awaitingNextNumber = false;
            } else {
                // Prevent multiple leading zeros, unless it's "0."
                if (currentInput === '0' && number !== '.') {
                    currentInput = number;
                } else if (number === '.' && currentInput.includes('.')) {
                    // Do nothing if decimal already exists
                } else {
                    currentInput += number;
                }
            }
            updateDisplay();
        }

        function handleOperator(nextOperator) {
            const inputValue = parseFloat(currentInput);

            if (isNaN(inputValue) && currentInput !== 'Error') {
                currentInput = 'Error';
                updateDisplay();
                awaitingNextNumber = true;
                return;
            }

            if (operator && awaitingNextNumber) {
                operator = nextOperator;
                return;
            }

            if (previousInput === '') {
                previousInput = inputValue;
            } else if (operator) {
                const result = operate(parseFloat(previousInput), inputValue, operator);
                if (result === 'Error') {
                    currentInput = 'Error';
                    previousInput = '';
                    operator = null;
                    awaitingNextNumber = true;
                    updateDisplay();
                    return;
                }
                currentInput = String(result);
                previousInput = result;
            }

            operator = nextOperator;
            awaitingNextNumber = true;
            updateDisplay();
        }

        function calculate() {
            const prev = parseFloat(previousInput);
            const current = parseFloat(currentInput);

            if (currentInput === 'Error') return;

            if (operator === null) {
                currentInput = currentInput === '' ? '0' : currentInput;
                updateDisplay();
                awaitingNextNumber = true;
                return;
            }

            if (isNaN(prev) || isNaN(current)) {
                currentInput = 'Error';
                updateDisplay();
                previousInput = '';
                operator = null;
                awaitingNextNumber = true;
                return;
            }

            const result = operate(prev, current, operator);

            if (result === 'Error') {
                currentInput = 'Error';
                updateDisplay();
            } else {
                currentInput = String(result);
                updateDisplay();
            }
            previousInput = '';
            operator = null;
            awaitingNextNumber = true;
        }

        function operate(a, b, op) {
            switch (op) {
                case '+': return a + b;
                case '-': return a - b;
                case '*': return a * b;
                case '/':
                    if (b === 0) return 'Error';
                    return a / b;
                default: return 'Error';
            }
        }

        // Initial display setup
        updateDisplay();

        // Attach event listeners
        document.querySelectorAll('.number').forEach(button => {
            button.addEventListener('click', () => inputNumber(button.textContent));
        });

        document.querySelectorAll('.operator').forEach(button => {
            button.addEventListener('click', () => handleOperator(button.textContent));
        });

        document.getElementById('equals').addEventListener('click', calculate);
        document.getElementById('clear').addEventListener('click', clearAll);
        document.getElementById('decimal').addEventListener('click', () => inputNumber('.'));
    </script>
</body>
</html>"""
import os
output_dir = "workspace"
os.makedirs(output_dir, exist_ok=True)
output_file_path = os.path.join(output_dir, "calculator.html")
with open(output_file_path, "w") as f:
    f.write(html_content)
print(f"ARTIFACT: {output_file_path}")