import pathlib

html_content = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Scientific Calculator</title>
    <style>
        body {
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            display: flex;
            justify-content: center;
            align-items: center;
            min-height: 100vh;
            margin: 0;
            background-color: #f0f2f5;
            color: #333;
        }

        .calculator {
            background-color: #ffffff;
            border-radius: 15px;
            box-shadow: 0 10px 30px rgba(0, 0, 0, 0.1);
            padding: 20px;
            width: 380px; /* Slightly wider to accommodate more buttons */
            max-width: 95%;
            display: flex;
            flex-direction: column;
            gap: 15px;
        }

        .display-container {
            background-color: #f0f0f0;
            border-radius: 10px;
            padding: 15px;
            text-align: right;
            min-height: 100px;
            display: flex;
            flex-direction: column;
            justify-content: space-around;
            word-wrap: break-word;
            word-break: break-all;
        }

        #expression-display {
            font-size: 1.5em;
            color: #555;
            min-height: 30px;
        }

        #result-display {
            font-size: 2.5em;
            font-weight: bold;
            color: #333;
            min-height: 40px;
        }

        .buttons-grid {
            display: grid;
            grid-template-columns: repeat(5, 1fr); /* 5 columns for numbers and operators */
            gap: 10px;
        }

        button {
            background-color: #e0e0e0;
            border: none;
            border-radius: 8px;
            padding: 15px 0;
            font-size: 1.1em; /* Slightly smaller font for more buttons */
            cursor: pointer;
            transition: background-color 0.2s, transform 0.1s;
            color: #333;
            font-weight: 500;
        }

        button:hover {
            background-color: #d0d0d0;
        }

        button:active {
            transform: scale(0.98);
        }

        button.operator {
            background-color: #ffe0b2;
            color: #e65100;
        }

        button.operator:hover {
            background-color: #ffd59a;
        }

        button.function {
            background-color: #c8e6c9;
            color: #2e7d32;
        }

        button.function:hover {
            background-color: #a5d6a7;
        }

        button.constant {
            background-color: #bbdefb;
            color: #1565c0;
        }

        button.constant:hover {
            background-color: #90caf9;
        }

        button.clear {
            background-color: #ffcdd2;
            color: #d32f2f;
        }

        button.clear:hover {
            background-color: #ef9a9a;
        }

        button.equals {
            background-color: #a5d6a7;
            color: #2e7d32;
            grid-column: span 2; /* Make equals button span 2 columns */
        }
        button.equals:hover {
            background-color: #81c784;
        }

        .btn-zero {
            grid-column: span 2;
        }
    </style>
</head>
<body>
    <div class="calculator">
        <div class="display-container">
            <div id="expression-display"></div>
            <div id="result-display">0</div>
        </div>
        <div class="buttons-grid">
            <button class="clear" onclick="allClear()">AC</button>
            <button class="clear" onclick="clearLast()">C</button>
            <button class="function" onclick="appendChar('(')">(</button>
            <button class="function" onclick="appendChar(')')">)</button>
            <button class="operator" onclick="appendChar('%')">%</button>

            <button class="function" onclick="appendChar('sin(')">sin</button>
            <button class="function" onclick="appendChar('cos(')">cos</button>
            <button class="function" onclick="appendChar('tan(')">tan</button>
            <button class="function" onclick="appendChar('asin(')">asin</button>
            <button class="function" onclick="appendChar('acos(')">acos</button>
            
            <button class="function" onclick="appendChar('atan(')">atan</button>
            <button class="function" onclick="appendChar('sqrt(')">sqrt</button>
            <button class="function" onclick="appendChar('log(')">log</button>
            <button class="function" onclick="appendChar('ln(')">ln</button>
            <button class="function" onclick="appendChar('exp(')">e^x</button>
            
            <button class="constant" onclick="appendChar('π')">π</button>
            <button class="constant" onclick="appendChar('e')">e</button>
            <button class="operator" onclick="appendChar('^')">^</button>
            <button class="operator" onclick="appendChar('!')">!</button>
            <button class="operator" onclick="appendChar('/')">/</button>

            <button onclick="appendChar('7')">7</button>
            <button onclick="appendChar('8')">8</button>
            <button onclick="appendChar('9')">9</button>
            <button class="operator" onclick="appendChar('*')">*</button>
            <button class="operator" onclick="appendChar('-')">-</button>

            <button onclick="appendChar('4')">4</button>
            <button onclick="appendChar('5')">5</button>
            <button onclick="appendChar('6')">6</button>
            <button class="operator" onclick="appendChar('+')">+</button>
            <button class="equals" onclick="evaluateExpression()">=</button>

            <button onclick="appendChar('1')">1</button>
            <button onclick="appendChar('2')">2</button>
            <button onclick="appendChar('3')">3</button>
            <button class="btn-zero" onclick="appendChar('0')">0</button>
            <button onclick="appendChar('.')">.</button>
        </div>
    </div>

    <script>
        const expressionDisplay = document.getElementById('expression-display');
        const resultDisplay = document.getElementById('result-display');
        let currentExpression = '';
        let lastResult = '';

        function isOperator(char) {
            return ['+', '-', '*', '/', '%', '^'].includes(char);
        }

        function isDigit(char) {
            return char >= '0' && char <= '9';
        }

        function isConstant(char) {
            return char === 'π' || char === 'e';
        }

        function isFunctionCall(char) {
            return char.endsWith('(') && char.length > 1; // e.g., "sin("
        }

        function appendChar(char) {
            if (resultDisplay.textContent !== '0' && resultDisplay.textContent !== '' && resultDisplay.textContent !== 'Error') {
                // If a new digit/constant is pressed after a result, clear everything for new calculation
                if (isDigit(char) || isConstant(char) || isFunctionCall(char) || char === '(') {
                    allClear();
                } else if (isOperator(char) || char === '!' || char === ')') {
                    // If operator/factorial/closing_paren is pressed after a successful calculation, continue with result
                    currentExpression = lastResult;
                    expressionDisplay.textContent = currentExpression;
                }
            }

            // Prevent starting with an operator, factorial, or closing parenthesis (unless it's part of a function like '!')
            if (currentExpression === '' && (isOperator(char) || (char === '!' && currentExpression.length === 0) || char === ')')) {
                return;
            }

            // Check for implied multiplication opportunities
            if (currentExpression !== '') {
                const lastChar = currentExpression.slice(-1);

                const isLastCharNum = isDigit(lastChar) || lastChar === '.';
                // 'e' constant, check for 'e^' as an exponential function prefix not the constant
                const isLastCharConstant = lastChar === 'π' || (lastChar === 'e' && currentExpression.length > 1 && currentExpression.slice(-2) !== '^e');
                const isLastCharCloseParen = lastChar === ')';

                const isCurrentCharNum = isDigit(char);
                const isCurrentCharConstant = char === 'π' || char === 'e';
                const isCurrentCharOpenParen = char === '(';
                const isCurrentCharFunctionCallChar = isFunctionCall(char); // e.g., "sin("

                // Implied multiplication between:
                // (Number | Constant | Closing Paren) AND (Opening Paren | Function Call | Constant | Number)
                if ((isLastCharNum || isLastCharConstant || isLastCharCloseParen) &&
                    (isCurrentCharOpenParen || isCurrentCharFunctionCallChar || isCurrentCharConstant || isCurrentCharNum)) {
                    currentExpression += '*';
                }
            }
            
            currentExpression += char;
            expressionDisplay.textContent = currentExpression;
            resultDisplay.textContent = '0'; // Clear result when new input starts
        }

        function clearLast() {
            currentExpression = currentExpression.slice(0, -1);
            expressionDisplay.textContent = currentExpression;
            if (currentExpression === '') {
                resultDisplay.textContent = '0';
            }
        }

        function allClear() {
            currentExpression = '';
            lastResult = '';
            expressionDisplay.textContent = '';
            resultDisplay.textContent = '0';
        }

        function _factorial_(n) {
            if (typeof n !== 'number' || !Number.isFinite(n)) {
                throw new Error("Factorial argument must be a finite number.");
            }
            if (n < 0) {
                throw new Error("Factorial of negative number is undefined.");
            }
            if (n !== Math.floor(n)) {
                throw new Error("Factorial of non-integer is undefined.");
            }
            if (n > 20) { // Practical limit for standard JS numbers due to precision/overflow
                throw new Error("Factorial of number > 20 might be imprecise or too large.");
            }
            if (n === 0 || n === 1) {
                return 1;
            }
            let result = 1;
            for (let i = 2; i <= n; i++) {
                result *= i;
            }
            return result;
        }

        function evaluateExpression() {
            if (currentExpression === '') {
                resultDisplay.textContent = '0';
                return;
            }

            let expression = currentExpression;

            try {
                // 1. Factorial: Must be evaluated before constants or functions
                // Matches a number (integer or float) or a closing parenthesis, followed by '!'
                // Example: 5! -> _factorial_(5), (2+3)! -> _factorial_((2+3))
                expression = expression.replace(/(\d+(\.\d+)?|\))\!/g, '_factorial_($1)');

                // 2. Constants
                expression = expression.replace(/π/g, 'Math.PI');
                // 'e' constant, but not 'exp' function name. Use negative lookahead.
                expression = expression.replace(/e(?!xp)/g, 'Math.E');

                // 3. Function mappings
                expression = expression.replace(/sqrt\(/g, 'Math.sqrt(');
                expression = expression.replace(/log\(/g, 'Math.log10('); // log (base 10)
                expression = expression.replace(/ln\(/g, 'Math.log(');    // natural log (base e)
                expression = expression.replace(/sin\(/g, 'Math.sin(');
                expression = expression.replace(/cos\(/g, 'Math.cos(');
                expression = expression.replace(/tan\(/g, 'Math.tan(');
                expression = expression.replace(/asin\(/g, 'Math.asin(');
                expression = expression.replace(/acos\(/g, 'Math.acos(');
                expression = expression.replace(/atan\(/g, 'Math.atan(');
                expression = expression.replace(/exp\(/g, 'Math.exp('); // e^x function

                // 4. Power operator: '^' to '**'
                expression = expression.replace(/\^/g, '**');

                // 5. Modulo operator: '%' in JS is standard, no replacement needed

                let result = eval(expression);

                // Error Handling for results
                if (isNaN(result)) {
                    if (expression.includes('Math.log(') || expression.includes('Math.log10(')) {
                        throw new Error("Logarithm of non-positive number.");
                    }
                    if (expression.includes('Math.sqrt(') && currentExpression.includes('-')) { // check if negative was in original expression
                        throw new Error("Square root of negative number.");
                    }
                    throw new Error("Invalid input.");
                }
                if (!Number.isFinite(result)) {
                    if (result === Infinity) {
                        if (expression.includes('/0')) throw new Error("Division by zero.");
                        throw new Error("Result is too large (infinity).");
                    }
                    if (result === -Infinity) {
                        throw new Error("Result is too small (negative infinity).");
                    }
                    throw new Error("Result is undefined.");
                }

                // Round result to avoid floating point inaccuracies for display
                result = parseFloat(result.toFixed(10)); 

                lastResult = result.toString();
                resultDisplay.textContent = result;
                currentExpression = result.toString(); // Set current expression to the result for continued calculations
                expressionDisplay.textContent = result.toString(); // Update expression display with the result
            } catch (error) {
                resultDisplay.textContent = 'Error';
                expressionDisplay.textContent = error.message || 'Invalid Expression';
                currentExpression = ''; // Clear expression on error
                lastResult = '';
            }
        }
    </script>
</body>
</html>
"""

# Write the HTML content to the specified file
file_path = pathlib.Path("workspace/calculator.html")
file_path.parent.mkdir(parents=True, exist_ok=True)
file_path.write_text(html_content)

print("ARTIFACT: workspace/calculator.html")