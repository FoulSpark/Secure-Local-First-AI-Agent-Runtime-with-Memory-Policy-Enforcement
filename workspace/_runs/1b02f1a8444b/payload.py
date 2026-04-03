import pathlib

def create_calculator_html():
    html_content = """<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Simple Calculator</title>
    <style>
        body {
            font-family: 'Arial', sans-serif;
            display: flex;
            justify-content: center;
            align-items: center;
            min-height: 100vh;
            background-color: #f0f0f0;
            margin: 0;
            user-select: none; /* Prevent text selection on calculator buttons */
        }

        #calculator-container {
            border: 1px solid #ccc;
            border-radius: 10px;
            box-shadow: 0 0 20px rgba(0,0,0,0.1);
            width: 320px; /* Standard calculator width */
            overflow: hidden;
            background-color: #333;
            display: flex;
            flex-direction: column;
        }

        .calculator-screen {
            background-color: #222;
            color: #fff;
            font-size: 2.5em;
            text-align: right;
            padding: 20px;
            box-sizing: border-box;
            overflow-x: auto; /* Scroll if number is too long */
            white-space: nowrap;
            border-top-left-radius: 10px;
            border-top-right-radius: 10px;
            min-height: 80px; /* Ensure display has a minimum height */
            display: flex;
            align-items: center; /* Vertically center content */
            justify-content: flex-end; /* Align content to the right */
        }

        .calculator-buttons {
            display: grid;
            grid-template-columns: repeat(4, 1fr);
            grid-gap: 1px; /* Small gap between buttons */
            background-color: #555; /* To show gaps */
            border-bottom-left-radius: 10px;
            border-bottom-right-radius: 10px;
        }

        .calculator-buttons button {
            padding: 20px;
            font-size: 1.5em;
            border: none;
            outline: none;
            cursor: pointer;
            background-color: #e0e0e0;
            color: #333;
            transition: background-color 0.2s;
            min-height: 70px; /* Ensure buttons have a minimum height */
        }

        .calculator-buttons button:hover {
            background-color: #d0d0d0;
        }

        .calculator-buttons .operator {
            background-color: #f0a030;
            color: #fff;
        }

        .calculator-buttons .operator:hover {
            background-color: #e09020;
        }

        .calculator-buttons .clear {
            background-color: #c04040;
            color: #fff;
        }

        .calculator-buttons .clear:hover {
            background-color: #a03030;
        }

        .calculator-buttons .equals {
            background-color: #40c040;
            color: #fff;
        }

        .calculator-buttons .equals:hover {
            background-color: #30a030;
        }

        /* Styling for '0' button to span two columns in the last row */
        .calculator-buttons .zero-btn {
            grid-column: span 2;
            border-bottom-left-radius: 10px; /* Rounded corner for the 0 button */
        }
        /* Styling for the equals button in the last row, ensuring it has bottom right radius */
        .calculator-buttons .equals:last-child {
            border-bottom-right-radius: 10px;
        }
    </style>
</head>
<body>
    <div id="calculator-container">
        <div id="display" class="calculator-screen">0</div>
        <div class="calculator-buttons">
            <button class="clear" value="clear">C</button>
            <button class="operator" value="/">/</button>
            <button class="operator" value="*">*</button>
            <button class="operator" value="-">-</button>

            <button class="number" value="7">7</button>
            <button class="number" value="8">8</button>
            <button class="number" value="9">9</button>
            <button class="operator" value="+">+</button>

            <button class="number" value="4">4</button>
            <button class="number" value="5">5</button>
            <button class="number" value="6">6</button>
            <button class="decimal" value=".">.</button>

            <button class="number" value="1">1</button>
            <button class="number" value="2">2</button>
            <button class="number" value="3">3</button>
            <button class="equals" value="=">=</button>

            <button class="number zero-btn" value="0">0</button>
            <!-- '.' and '=' buttons will follow '0' in the grid flow. -->
        </div>
    </div>

    <script>
        document.addEventListener('DOMContentLoaded', () => {
            const display = document.getElementById('display');
            const buttons = document.querySelector('.calculator-buttons');

            let displayValue = '0';
            let firstOperand = null;
            let operator = null;
            let waitingForSecondOperand = false;

            function updateDisplay() {
                // Ensure display does not show 'NaN' or 'Infinity' from JS calculation if not handled by 'Error'
                if (displayValue === 'NaN' || displayValue === 'Infinity' || displayValue === '-Infinity') {
                    display.textContent = 'Error';
                    // Reset calculator state if an unhandled error occurs
                    firstOperand = null;
                    operator = null;
                    waitingForSecondOperand = true;
                    return;
                }
                display.textContent = displayValue;
            }

            function inputDigit(digit) {
                if (displayValue === 'Error') { // Clear error state on new digit input
                    displayValue = digit;
                    waitingForSecondOperand = false;
                } else if (waitingForSecondOperand === true) {
                    displayValue = digit;
                    waitingForSecondOperand = false;
                } else {
                    // Prevent multiple leading zeros for non-decimal numbers, but allow '0.'
                    if (displayValue === '0' && digit !== '.') {
                        displayValue = digit;
                    } else {
                        displayValue += digit;
                    }
                }
                updateDisplay();
            }

            function inputDecimal(dot) {
                if (displayValue === 'Error') { // Clear error state on new decimal input
                    displayValue = '0.';
                    waitingForSecondOperand = false;
                    updateDisplay();
                    return;
                }
                // If an operator was just pressed, or after equals, start a new number with '0.'
                if (waitingForSecondOperand === true) {
                    displayValue = '0.';
                    waitingForSecondOperand = false;
                    updateDisplay();
                    return;
                }
                // Only add a decimal if one isn't already present in the current number
                if (!displayValue.includes(dot)) {
                    displayValue += dot;
                }
                updateDisplay();
            }

            function handleOperator(nextOperator) {
                const inputValue = parseFloat(displayValue);

                // If an operator is already set and we are waiting for the second operand,
                // it means the user is changing the operator, so update it.
                if (operator && waitingForSecondOperand) {
                    operator = nextOperator;
                    return;
                }

                // Convert displayValue to a number. If 'Error', reset.
                if (displayValue === 'Error') {
                    firstOperand = null;
                    displayValue = '0'; // Reset display to 0 for next operation
                } else if (!isNaN(inputValue)) { // Ensure inputValue is a valid number
                    if (firstOperand === null) {
                        firstOperand = inputValue;
                    } else if (operator) {
                        const result = performCalculation[operator](firstOperand, inputValue);
                        if (result === 'Error') { // Handle division by zero during consecutive operations
                            displayValue = 'Error';
                            firstOperand = null;
                            operator = null;
                            waitingForSecondOperand = true;
                            updateDisplay();
                            return;
                        }
                        displayValue = String(result);
                        firstOperand = result;
                    }
                }
                
                waitingForSecondOperand = true;
                operator = nextOperator;
                updateDisplay();
            }

            const performCalculation = {
                '/': (firstOperand, secondOperand) => {
                    if (secondOperand === 0) {
                        return 'Error'; // Custom error message for division by zero
                    }
                    return firstOperand / secondOperand;
                },
                '*': (firstOperand, secondOperand) => firstOperand * secondOperand,
                '+': (firstOperand, secondOperand) => firstOperand + secondOperand,
                '-': (firstOperand, secondOperand) => firstOperand - secondOperand
            };

            function resetCalculator() {
                displayValue = '0';
                firstOperand = null;
                operator = null;
                waitingForSecondOperand = false;
                updateDisplay();
            }

            buttons.addEventListener('click', (event) => {
                const { target } = event;
                if (!target.matches('button')) {
                    return;
                }

                if (target.classList.contains('operator')) {
                    handleOperator(target.value);
                    return;
                }

                if (target.classList.contains('number')) {
                    inputDigit(target.value);
                    return;
                }

                if (target.classList.contains('decimal')) {
                    inputDecimal(target.value);
                    return;
                }

                if (target.classList.contains('clear')) {
                    resetCalculator();
                    return;
                }

                if (target.classList.contains('equals')) {
                    if (firstOperand === null || operator === null) {
                        // If there's no first operand or no operator, there's nothing to calculate.
                        // Or if display is already 'Error', just return.
                        if (displayValue === 'Error') return;
                        return; 
                    }
                    
                    // Special case: pressing '=' immediately after an operator (e.g., '5 + =')
                    // This implies using the first operand as the second operand.
                    if (waitingForSecondOperand) {
                        const result = performCalculation[operator](firstOperand, firstOperand);
                        if (result === 'Error') {
                            displayValue = 'Error';
                        } else {
                            displayValue = String(result);
                        }
                        firstOperand = null;
                        operator = null;
                        waitingForSecondOperand = true; // Next input should clear
                        updateDisplay();
                        return;
                    }

                    const secondOperand = parseFloat(displayValue);
                    let result = performCalculation[operator](firstOperand, secondOperand);

                    if (result === 'Error') {
                        displayValue = 'Error';
                    } else {
                        // Avoid displaying long decimals due to floating point inaccuracies, round to a reasonable precision
                        if (typeof result === 'number' && !Number.isInteger(result)) {
                           result = parseFloat(result.toFixed(10)); 
                        }
                        displayValue = String(result);
                    }
                    firstOperand = null;
                    operator = null;
                    waitingForSecondOperand = true; // Next input after equals should clear display
                    updateDisplay();
                    return;
                }
            });

            updateDisplay(); // Initialize display when the page loads
        });
    </script>
</body>
</html>"""

    output_path = pathlib.Path("workspace/calculator.html")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html_content)
    print(f"ARTIFACT: {output_path}")

create_calculator_html()