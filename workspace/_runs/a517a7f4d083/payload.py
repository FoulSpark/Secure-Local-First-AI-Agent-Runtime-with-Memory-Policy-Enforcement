import os

def generate_calculator_html():
    html_content = """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Calculator</title>
        <style>
            body {
                display: flex;
                justify-content: center;
                align-items: center;
                min-height: 100vh;
                background-color: #f0f0f0;
                font-family: 'Arial', sans-serif;
                margin: 0;
            }
            .calculator {
                background-color: #333;
                border-radius: 10px;
                box-shadow: 0 0 20px rgba(0, 0, 0, 0.5);
                padding: 20px;
                width: 300px;
            }
            .display {
                background-color: #222;
                color: #0f0;
                font-size: 2.5em;
                text-align: right;
                padding: 10px 15px;
                border-radius: 5px;
                margin-bottom: 15px;
                height: 50px;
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
                background-color: #555;
                color: #fff;
                border: none;
                border-radius: 5px;
                padding: 20px;
                font-size: 1.5em;
                cursor: pointer;
                transition: background-color 0.2s;
                user-select: none;
            }
            .button:hover {
                background-color: #777;
            }
            .button:active {
                background-color: #999;
            }
            .button.operator {
                background-color: #ff9500;
            }
            .button.operator:hover {
                background-color: #ffad33;
            }
            .button.equals {
                background-color: #007aff;
            }
            .button.equals:hover {
                background-color: #3399ff;
            }
            .button.clear {
                background-color: #d32f2f;
            }
            .button.clear:hover {
                background-color: #e57373;
            }
            .button.zero {
                grid-column: span 2;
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
                <button class="button" onclick="appendNumber('7')">7</button>
                <button class="button" onclick="appendNumber('8')">8</button>
                <button class="button" onclick="appendNumber('9')">9</button>
                <button class="button operator" onclick="appendOperation('-')">-</button>
                <button class="button" onclick="appendNumber('4')">4</button>
                <button class="button" onclick="appendNumber('5')">5</button>
                <button class="button" onclick="appendNumber('6')">6</button>
                <button class="button operator" onclick="appendOperation('+')">+</button>
                <button class="button" onclick="appendNumber('1')">1</button>
                <button class="button" onclick="appendNumber('2')">2</button>
                <button class="button" onclick="appendNumber('3')">3</button>
                <button class="button equals" onclick="calculateResult()">=</button>
                <button class="button zero" onclick="appendNumber('0')">0</button>
                <button class="button" onclick="appendNumber('.')">.</button>
            </div>
        </div>

        <script>
            let displayValue = '0';
            let firstOperand = null;
            let operator = null;
            let waitingForSecondOperand = false;

            const display = document.getElementById('display');

            function updateDisplay() {
                display.textContent = displayValue;
            }

            function appendNumber(number) {
                if (waitingForSecondOperand) {
                    displayValue = number;
                    waitingForSecondOperand = false;
                } else {
                    if (number === '.' && displayValue.includes('.')) {
                        return; // Prevent multiple decimal points
                    }
                    displayValue = displayValue === '0' && number !== '.' ? number : displayValue + number;
                }
                updateDisplay();
            }

            function appendOperation(nextOperator) {
                const inputValue = parseFloat(displayValue);

                if (firstOperand === null && !isNaN(inputValue)) {
                    firstOperand = inputValue;
                } else if (operator) {
                    const result = performCalculation(firstOperand, operator, inputValue);
                    if (result === "Error") {
                        displayValue = "Error";
                        firstOperand = null;
                        operator = null;
                        waitingForSecondOperand = false;
                        updateDisplay();
                        return;
                    }
                    displayValue = String(result);
                    firstOperand = result;
                }

                waitingForSecondOperand = true;
                operator = nextOperator;
                updateDisplay();
            }

            function calculateResult() {
                if (firstOperand === null || operator === null) {
                    return;
                }

                const inputValue = parseFloat(displayValue);
                if (isNaN(inputValue)) {
                    return;
                }

                const result = performCalculation(firstOperand, operator, inputValue);

                if (result === "Error") {
                    displayValue = "Error";
                } else {
                    displayValue = String(result);
                }

                firstOperand = null;
                operator = null;
                waitingForSecondOperand = false;
                updateDisplay();
            }

            function performCalculation(first, op, second) {
                if (op === '+') {
                    return first + second;
                } else if (op === '-') {
                    return first - second;
                } else if (op === '*') {
                    return first * second;
                } else if (op === '/') {
                    if (second === 0) {
                        return "Error"; // Handle division by zero
                    }
                    return first / second;
                }
                return second; // Should not happen with valid ops
            }

            function clearDisplay() {
                displayValue = '0';
                firstOperand = null;
                operator = null;
                waitingForSecondOperand = false;
                updateDisplay();
            }

            updateDisplay(); // Initialize display
        </script>
    </body>
    </html>
    """
    
    # Ensure the workspace directory exists
    os.makedirs('workspace', exist_ok=True)
    
    file_path = 'workspace/calculator.html'
    with open(file_path, 'w') as f:
        f.write(html_content)
    
    print(f"ARTIFACT: {file_path}")

generate_calculator_html()