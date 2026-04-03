import os

def generate_html_content():
    # Using chr(123) and chr(125) to properly escape JavaScript template literal braces from Python's f-string.
    # This prevents Python from interpreting the `{}` inside `${}` as its own f-string expressions.
    js_template_literal_open_brace = chr(123)
    js_template_literal_close_brace = chr(125)

    html_template = f"""
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Local Chess Game</title>
    <style>
        body {{
            font-family: Arial, sans-serif;
            display: flex;
            justify-content: center;
            align-items: center;
            min-height: 100vh;
            margin: 0;
            background-color: #f0f0f0;
        }}
        #game-container {{
            text-align: center;
            background-color: #fff;
            padding: 20px;
            border-radius: 8px;
            box-shadow: 0 0 10px rgba(0, 0, 0, 0.1);
        }}
        h1 {{
            color: #333;
        }}
        #status-message {{
            margin-bottom: 15px;
            font-size: 1.2em;
            font-weight: bold;
            color: #333;
        }}
        #chessboard {{
            display: grid;
            grid-template-columns: repeat(8, 60px);
            grid-template-rows: repeat(8, 60px);
            width: 480px; /* 8 * 60px */
            height: 480px;
            border: 2px solid #333;
            margin: 0 auto;
            box-sizing: content-box; /* Ensure border doesn't add to width/height */
        }}
        .square {{
            width: 60px;
            height: 60px;
            display: flex;
            justify-content: center;
            align-items: center;
            font-size: 3em; /* Piece size */
            cursor: pointer;
            user-select: none;
        }}
        .light {{
            background-color: #f0d9b5; /* Light square color */
        }}
        .dark {{
            background-color: #b58863; /* Dark square color */
        }}
        .selected {{
            background-color: #a3d900; /* Selected square highlight */
        }}
        .possible-move {{
            background-color: #4CAF50; /* Possible move highlight */
            opacity: 0.8;
            border-radius: 5px; /* Slightly round the highlight */
        }}
        .in-check {{
            background-color: #ff4d4d; /* King in check highlight */
        }}
        .piece {{
            cursor: grab;
            line-height: 1; /* Adjust vertical alignment for unicode pieces */
        }}
        #promotion-dialog {{
            position: absolute; /* Overlay on top of everything */
            top: 50%;
            left: 50%;
            transform: translate(-50%, -50%);
            margin-top: 20px;
            padding: 15px;
            border: 1px solid #ccc;
            background-color: #eee;
            border-radius: 5px;
            z-index: 10; /* Ensure it's on top */
            box-shadow: 0 4px 8px rgba(0,0,0,0.2);
        }}
        #promotion-dialog p {{
            margin-top: 0;
            margin-bottom: 10px;
            font-weight: bold;
        }}
        #promotion-dialog button {{
            margin: 5px;
            padding: 10px 15px;
            font-size: 1em;
            cursor: pointer;
            border: 1px solid #ccc;
            border-radius: 4px;
            background-color: #f9f9f9;
        }}
        #promotion-dialog button:hover {{
            background-color: #e0e0e0;
        }}
    </style>
</head>
<body>
    <div id="game-container">
        <h1>Local Chess Game</h1>
        <div id="status-message">White to move</div>
        <div id="chessboard"></div>
        <div id="promotion-dialog" style="display: none;">
            <p>Promote pawn to:</p>
            <button data-piece="Q">Queen</button>
            <button data-piece="R">Rook</button>
            <button data-piece="B">Bishop</button>
            <button data-piece="N">Knight</button>
        </div>
    </div>
    <script>
        const BOARD_SIZE = 8;
        const board = [];
        let currentPlayer = 'white'; // 'white' or 'black'
        let selectedSquare = null; // {{row, col}}
        let possibleMoves = []; // Array of {{row, col}}
        let whiteKingMoved = false;
        let blackKingMoved = false;
        let whiteRook1Moved = false; // h1 (7,7)
        let whiteRook2Moved = false; // a1 (7,0)
        let blackRook1Moved = false; // h8 (0,7)
        let blackRook2Moved = false; // a8 (0,0)
        let enPassantTarget = null; // {{row, col}} of the square *behind* the pawn that just moved two squares
        let gameOver = false;
        let promotionPawnPosition = null; // {{row, col}} for pawn that reached 8th rank

        const PIECES = {{
            'wp': '♙', 'wn': '♘', 'wb': '♗', 'wr': '♖', 'wq': '♕', 'wk': '♔',
            'bp': '♟', 'bn': '♞', 'bb': '♝', 'br': '♜', 'bq': '♛', 'bk': '♚'
        }};

        const INITIAL_BOARD_STATE = [
            ['br', 'bn', 'bb', 'bq', 'bk', 'bb', 'bn', 'br'],
            ['bp', 'bp', 'bp', 'bp', 'bp', 'bp', 'bp', 'bp'],
            [null, null, null, null, null, null, null, null],
            [null, null, null, null, null, null, null, null],
            [null, null, null, null, null, null, null, null],
            [null, null, null, null, null, null, null, null],
            ['wp', 'wp', 'wp', 'wp', 'wp', 'wp', 'wp', 'wp'],
            ['wr', 'wn', 'wb', 'wq', 'wk', 'wb', 'wn', 'wr']
        ];

        function getPieceColor(piece) {{
            if (!piece) return null;
            return piece[0] === 'w' ? 'white' : 'black';
        }}

        function getPieceType(piece) {{
            if (!piece) return null;
            return piece[1]; // 'p', 'n', 'b', 'r', 'q', 'k'
        }}

        function isOutOfBounds(r, c) {{
            return r < 0 || r >= BOARD_SIZE || c < 0 || c >= BOARD_SIZE;
        }}

        function drawBoard() {{
            const chessboardDiv = document.getElementById('chessboard');
            chessboardDiv.innerHTML = ''; // Clear existing board
            for (let r = 0; r < BOARD_SIZE; r++) {{
                for (let c = 0; c < BOARD_SIZE; c++) {{
                    const squareDiv = document.createElement('div');
                    squareDiv.classList.add('square');
                    squareDiv.classList.add((r + c) % 2 === 0 ? 'light' : 'dark');
                    squareDiv.dataset.row = r;
                    squareDiv.dataset.col = c;

                    const piece = board[r][c];
                    if (piece) {{
                        const pieceSpan = document.createElement('span');
                        pieceSpan.classList.add('piece');
                        pieceSpan.textContent = PIECES[piece];
                        pieceSpan.style.color = getPieceColor(piece) === 'white' ? '#FFFFFF' : '#000000'; // White pieces white, black pieces black
                        squareDiv.appendChild(pieceSpan);
                    }}
                    chessboardDiv.appendChild(squareDiv);
                }}
            }}

            // Highlight selected square
            if (selectedSquare) {{
                const {{ row, col }} = selectedSquare;
                const squareDiv = chessboardDiv.querySelector(`[data-row="${js_template_literal_open_brace}row{js_template_literal_close_brace}"][data-col="${js_template_literal_open_brace}col{js_template_literal_close_brace}"]`);
                if (squareDiv) squareDiv.classList.add('selected');
            }}

            // Highlight possible moves
            possibleMoves.forEach(({{ row, col }}) => {{
                const squareDiv = chessboardDiv.querySelector(`[data-row="${js_template_literal_open_brace}row{js_template_literal_close_brace}"][data-col="${js_template_literal_open_brace}col{js_template_literal_close_brace}"]`);
                if (squareDiv) squareDiv.classList.add('possible-move');
            }});

            // Highlight king in check
            const kingPos = getKingPosition(currentPlayer, board);
            if (kingPos && isKingInCheck(board, currentPlayer)) {{
                const {{ row, col }} = kingPos;
                const squareDiv = chessboardDiv.querySelector(`[data-row="${js_template_literal_open_brace}row{js_template_literal_close_brace}"][data-col="${js_template_literal_open_brace}col{js_template_literal_close_brace}"]`);
                if (squareDiv) squareDiv.classList.add('in-check');
            }}
        }}

        function initializeBoard() {{
            for (let r = 0; r < BOARD_SIZE; r++) {{
                board[r] = [];
                for (let c = 0; c < BOARD_SIZE; c++) {{
                    board[r][c] = INITIAL_BOARD_STATE[r][c];
                }}
            }}
        }}

        function updateStatus(message) {{
            document.getElementById('status-message').textContent = message;
        }}

        function getKingPosition(player, boardState) {{
            const kingPiece = player === 'white' ? 'wk' : 'bk';
            for (let r = 0; r < BOARD_SIZE; r++) {{
                for (let c = 0; c < BOARD_SIZE; c++) {{
                    if (boardState[r][c] === kingPiece) {{
                        return {{ row: r, col: c }};
                    }}
                }}
            }}
            return null;
        }}

        function isSquareAttacked(targetR, targetC, attackingPlayer, boardState) {{
            for (let r = 0; r < BOARD_SIZE; r++) {{
                for (let c = 0; c < BOARD_SIZE; c++) {{
                    const piece = boardState[r][c];
                    if (piece && getPieceColor(piece) === attackingPlayer) {{
                        // Get pseudo-legal moves for *this* piece on the current board state,
                        // and crucially, *don't* filter for king safety here to avoid recursion.
                        // Pass 'true' to indicate we are checking for check for another piece's moves.
                        const pseudoMoves = getPseudoLegalMoves(r, c, piece, boardState, true);
                        if (pseudoMoves.some(move => move.row === targetR && move.col === targetC)) {{
                            return true;
                        }}
                    }}
                }}
            }}
            return false;
        }}

        function isKingInCheck(boardState, player) {{
            const kingPos = getKingPosition(player, boardState);
            if (!kingPos) return false;
            const opponentPlayer = player === 'white' ? 'black' : 'white';
            return isSquareAttacked(kingPos.row, kingPos.col, opponentPlayer, boardState);
        }}

        function getPseudoLegalMoves(r, c, piece, boardState, isCheckingCheck = false) {{
            const moves = [];
            if (!piece) return moves;

            const playerColor = getPieceColor(piece);
            const pieceType = getPieceType(piece);

            function addSlidingMoves(dr, dc) {{
                for (let i = 1; i < BOARD_SIZE; i++) {{
                    const newR = r + dr * i;
                    const newC = c + dc * i;
                    if (isOutOfBounds(newR, newC)) break;

                    const targetPiece = boardState[newR][newC];
                    if (!targetPiece) {{ // Empty square
                        moves.push({{ row: newR, col: newC }});
                    }} else {{ // Occupied square
                        if (getPieceColor(targetPiece) !== playerColor) {{ // Opponent's piece
                            moves.push({{ row: newR, col: newC }}); // Capture
                        }}
                        break; // Blocked
                    }}
                }}
            }}

            switch (pieceType) {{
                case 'p': // Pawn
                    const direction = playerColor === 'white' ? -1 : 1;
                    const startRow = playerColor === 'white' ? 6 : 1;

                    // One square forward
                    let newR = r + direction;
                    if (!isOutOfBounds(newR, c) && !boardState[newR][c]) {{
                        moves.push({{ row: newR, col: c }});
                        // Two squares forward (from starting position)
                        if (r === startRow) {{
                            newR = r + 2 * direction;
                            if (!isOutOfBounds(newR, c) && !boardState[newR][c] && !boardState[r + direction][c]) {{
                                moves.push({{ row: newR, col: c }});
                            }}
                        }}
                    }}

                    // Captures
                    const captureCols = [c - 1, c + 1];
                    for (const colOffset of captureCols) {{
                        const targetR = r + direction;
                        const targetC = colOffset;
                        if (!isOutOfBounds(targetR, targetC)) {{
                            const targetPiece = boardState[targetR][targetC];
                            if (targetPiece && getPieceColor(targetPiece) !== playerColor) {{
                                moves.push({{ row: targetR, col: targetC }});
                            }}
                        }}
                    }}

                    // En passant (only if not checking for check recursively)
                    if (!isCheckingCheck && enPassantTarget) {{
                        const {{ row: epR, col: epC }} = enPassantTarget;
                        if (epR === r + direction && (epC === c - 1 || epC === c + 1)) {{
                            // The pawn that just moved 2 squares should be on the same row as current pawn, target column
                            const pawnToCaptureR = r;
                            const pawnToCaptureC = epC;
                            const pieceOnEnPassantSquare = boardState[pawnToCaptureR][pawnToCaptureC];
                            if(pieceOnEnPassantSquare && getPieceType(pieceOnEnPassantSquare) === 'p' && getPieceColor(pieceOnEnPassantSquare) !== playerColor) {{
                                moves.push({{ row: epR, col: epC, enPassant: true }});
                            }}
                        }}
                    }}
                    break;

                case 'n': // Knight
                    // Formatted to avoid SyntaxError with f-string and '}}),' sequence
                    const knightMoves = [
                        {{ dr: -2, dc: -1 }},
                        {{ dr: -2, dc: 1 }},
                        {{ dr: -1, dc: -2 }},
                        {{ dr: -1, dc: 2 }},
                        {{ dr: 1, dc: -2 }},
                        {{ dr: 1, dc: 2 }},
                        {{ dr: 2, dc: -1 }},
                        {{ dr: 2, dc: 1 }}
                    ];
                    for (const move of knightMoves) {{
                        const newR = r + move.dr;
                        const newC = c + move.dc;
                        if (!isOutOfBounds(newR, newC)) {{
                            const targetPiece = boardState[newR][newC];
                            if (!targetPiece || getPieceColor(targetPiece) !== playerColor) {{
                                moves.push({{ row: newR, col: newC }});
                            }}
                        }}
                    }}
                    break;

                case 'b': // Bishop
                    addSlidingMoves(1, 1);
                    addSlidingMoves(1, -1);
                    addSlidingMoves(-1, 1);
                    addSlidingMoves(-1, -1);
                    break;

                case 'r': // Rook
                    addSlidingMoves(1, 0);
                    addSlidingMoves(-1, 0);
                    addSlidingMoves(0, 1);
                    addSlidingMoves(0, -1);
                    break;

                case 'q': // Queen
                    addSlidingMoves(1, 0); addSlidingMoves(-1, 0); addSlidingMoves(0, 1); addSlidingMoves(0, -1);
                    addSlidingMoves(1, 1); addSlidingMoves(1, -1); addSlidingMoves(-1, 1); addSlidingMoves(-1, -1);
                    break;

                case 'k': // King
                    const kingMoves = [
                        {{ dr: -1, dc: -1 }}, {{ dr: -1, dc: 0 }}, {{ dr: -1, dc: 1 }}},
                        {{ dr: 0, dc: -1 }},                     {{ dr: 0, dc: 1 }}},
                        {{ dr: 1, dc: -1 }}, {{ dr: 1, dc: 0 }}, {{ dr: 1, dc: 1 }}
                    ];
                    for (const move of kingMoves) {{
                        const newR = r + move.dr;
                        const newC = c + move.dc;
                        if (!isOutOfBounds(newR, newC)) {{
                            const targetPiece = boardState[newR][newC];
                            if (!targetPiece || getPieceColor(targetPiece) !== playerColor) {{
                                moves.push({{ row: newR, col: newC }});
                            }}
                        }}
                    }}

                    // Castling (only if not checking for check, king is not in check, and squares not attacked)
                    if (!isCheckingCheck && !isKingInCheck(boardState, playerColor)) {{
                        const homeRow = playerColor === 'white' ? 7 : 0;
                        const opponentColor = playerColor === 'white' ? 'black' : 'white';

                        // King side castling
                        if (c === 4 && ( // King must be on its initial square
                            (playerColor === 'white' && !whiteKingMoved && !whiteRook1Moved &&
                                !boardState[homeRow][5] && !boardState[homeRow][6] &&
                                !isSquareAttacked(homeRow, 5, opponentColor, boardState) &&
                                !isSquareAttacked(homeRow, 6, opponentColor, boardState)) ||
                            (playerColor === 'black' && !blackKingMoved && !blackRook1Moved &&
                                !boardState[homeRow][5] && !boardState[homeRow][6] &&
                                !isSquareAttacked(homeRow, 5, opponentColor, boardState) &&
                                !isSquareAttacked(homeRow, 6, opponentColor, boardState))
                        )) {{
                            moves.push({{ row: homeRow, col: 6, castling: 'king' }});
                        }}

                        // Queen side castling
                        if (c === 4 && ( // King must be on its initial square
                            (playerColor === 'white' && !whiteKingMoved && !whiteRook2Moved &&
                                !boardState[homeRow][1] && !boardState[homeRow][2] && !boardState[homeRow][3] &&
                                !isSquareAttacked(homeRow, 2, opponentColor, boardState) &&
                                !isSquareAttacked(homeRow, 3, opponentColor, boardState)) ||
                            (playerColor === 'black' && !blackKingMoved && !blackRook2Moved &&
                                !boardState[homeRow][1] && !boardState[homeRow][2] && !boardState[homeRow][3] &&
                                !isSquareAttacked(homeRow, 2, opponentColor, boardState) &&
                                !isSquareAttacked(homeRow, 3, opponentColor, boardState))
                        )) {{
                            moves.push({{ row: homeRow, col: 2, castling: 'queen' }});
                        }}
                    }}
                    break;
            }}
            return moves;
        }}

        function getLegalMoves(startR, startC) {{
            const piece = board[startR][startC];
            if (!piece || getPieceColor(piece) !== currentPlayer) return [];

            const pseudoMoves = getPseudoLegalMoves(startR, startC, piece, board);
            const legalMoves = [];

            pseudoMoves.forEach(move => {{
                const testBoard = board.map(row => [...row]); // Deep copy for testing

                const originalPiece = testBoard[startR][startC];
                const capturedPiece = testBoard[move.row][move.col]; // Can be null

                // Apply the trial move
                testBoard[move.row][move.col] = originalPiece;
                testBoard[startR][startC] = null;

                // Special handling for en passant capture during test
                if (move.enPassant) {{
                    const pawnToCaptureR = startR;
                    const pawnToCaptureC = move.col;
                    testBoard[pawnToCaptureR][pawnToCaptureC] = null;
                }}
                // Special handling for castling during test (move rook)
                if (move.castling === 'king') {{
                    const rookPiece = currentPlayer === 'white' ? 'wr' : 'br';
                    const homeRow = currentPlayer === 'white' ? 7 : 0;
                    testBoard[homeRow][5] = rookPiece;
                    testBoard[homeRow][7] = null;
                }} else if (move.castling === 'queen') {{
                    const rookPiece = currentPlayer === 'white' ? 'wr' : 'br';
                    const homeRow = currentPlayer === 'white' ? 7 : 0;
                    testBoard[homeRow][3] = rookPiece;
                    testBoard[homeRow][0] = null;
                }}

                if (!isKingInCheck(testBoard, currentPlayer)) {{
                    legalMoves.push(move);
                }}
            }});
            return legalMoves;
        }}

        function makeMove(startR, startC, endR, endC) {{
            const piece = board[startR][startC];
            const pieceType = getPieceType(piece);
            const playerColor = getPieceColor(piece);

            enPassantTarget = null; // Reset en passant target after every move

            // En Passant capture logic
            // Check if the move was a diagonal pawn move to an empty square, and it matches enPassantTarget
            if (pieceType === 'p' && Math.abs(startC - endC) === 1 && !board[endR][endC] &&
                enPassantTarget && endR === enPassantTarget.row && endC === enPassantTarget.col) {{
                const capturedPawnRow = startR; // Pawn to remove is on the startR of the capturing pawn
                const capturedPawnCol = endC; // And on the endC of the capturing pawn
                board[capturedPawnRow][capturedPawnCol] = null; // Remove captured pawn
            }}

            // Castling logic
            const homeRow = playerColor === 'white' ? 7 : 0;
            if (pieceType === 'k' && Math.abs(startC - endC) === 2) {{
                if (endC === 6) {{ // King side castling
                    const rookPiece = playerColor === 'white' ? 'wr' : 'br';
                    board[homeRow][5] = rookPiece;
                    board[homeRow][7] = null;
                }} else if (endC === 2) {{ // Queen side castling
                    const rookPiece = playerColor === 'white' ? 'wr' : 'br';
                    board[homeRow][3] = rookPiece;
                    board[homeRow][0] = null;
                }}
            }}

            // Update board with the piece's new position
            board[endR][endC] = piece;
            board[startR][startC] = null;

            // Update castling rights after a king or rook moves
            if (pieceType === 'k') {{
                if (playerColor === 'white') whiteKingMoved = true;
                else blackKingMoved = true;
            }} else if (pieceType === 'r') {{
                if (playerColor === 'white') {{
                    if (startR === 7 && startC === 7) whiteRook1Moved = true; // White h-rook (King-side)
                    if (startR === 7 && startC === 0) whiteRook2Moved = true; // White a-rook (Queen-side)
                }} else {{
                    if (startR === 0 && startC === 7) blackRook1Moved = true; // Black h-rook (King-side)
                    if (startR === 0 && startC === 0) blackRook2Moved = true; // Black a-rook (Queen-side)
                }}
            }}

            // Set en passant target if a pawn moved two squares
            if (pieceType === 'p' && Math.abs(startR - endR) === 2) {{
                enPassantTarget = {{ row: (startR + endR) / 2, col: endC }};
            }}

            // Pawn Promotion check
            if (pieceType === 'p' && (endR === 0 || endR === 7)) {{
                promotionPawnPosition = {{row: endR, col: endC}};
                showPromotionDialog(playerColor);
                return; // Stop here, promotion needs to happen before turn switch/game end check
            }}

            // If no promotion, proceed to next turn and game check
            switchTurn();
            drawBoard();
            checkGameEnd();
        }}

        function promotePawn(pieceTypeChar) {{
            if (!promotionPawnPosition) return;

            const {{row, col}} = promotionPawnPosition;
            const playerColor = getPieceColor(board[row][col]); // Get original pawn color
            const promotedPiece = playerColor === 'white' ? ('w' + pieceTypeChar.toLowerCase()) : ('b' + pieceTypeChar.toLowerCase());

            board[row][col] = promotedPiece; // Update board with promoted piece
            promotionPawnPosition = null; // Reset promotion state
            document.getElementById('promotion-dialog').style.display = 'none'; // Hide dialog

            switchTurn();
            drawBoard();
            checkGameEnd();
        }}

        function showPromotionDialog(playerColor) {{
            const dialog = document.getElementById('promotion-dialog');
            dialog.style.display = 'block';

            const buttons = dialog.querySelectorAll('button');
            buttons.forEach(button => {{
                button.onclick = () => promotePawn(button.dataset.piece);
            }});
        }}

        function switchTurn() {{
            currentPlayer = currentPlayer === 'white' ? 'black' : 'white';
            updateStatus(`$
                {js_template_literal_open_brace}currentPlayer.charAt(0).toUpperCase() + currentPlayer.slice(1){js_template_literal_close_brace} to move`);
        }}

        function checkGameEnd() {{
            if (gameOver) return;

            let hasLegalMoves = false;
            for (let r = 0; r < BOARD_SIZE; r++) {{
                for (let c = 0; c < BOARD_SIZE; c++) {{
                    const piece = board[r][c];
                    if (piece && getPieceColor(piece) === currentPlayer) {{
                        if (getLegalMoves(r, c).length > 0) {{
                            hasLegalMoves = true;
                            break;
                        }}
                    }}
                }}
                if (hasLegalMoves) break;
            }}

            const kingInCheck = isKingInCheck(board, currentPlayer);

            if (!hasLegalMoves) {{
                gameOver = true;
                if (kingInCheck) {{
                    updateStatus(`Checkmate! ${js_template_literal_open_brace}currentPlayer === 'white' ? 'Black' : 'White'{js_template_literal_close_brace} wins!`);
                }} else {{
                    updateStatus('Stalemate! Game drawn.');
                }}
                document.getElementById('chessboard').removeEventListener('click', handleSquareClick);
            }} else if (kingInCheck) {{
                updateStatus(`$
                    {js_template_literal_open_brace}currentPlayer.charAt(0).toUpperCase() + currentPlayer.slice(1){js_template_literal_close_brace} to move - CHECK!`);
            }} else {{
                updateStatus(`$
                    {js_template_literal_open_brace}currentPlayer.charAt(0).toUpperCase() + currentPlayer.slice(1){js_template_literal_close_brace} to move`);
            }}
        }}

        function handleSquareClick(event) {{
            if (gameOver || promotionPawnPosition) return;

            const targetSquare = event.target.closest('.square');
            if (!targetSquare) return;

            const row = parseInt(targetSquare.dataset.row);
            const col = parseInt(targetSquare.dataset.col);

            const clickedPiece = board[row][col];
            const clickedPieceColor = getPieceColor(clickedPiece);

            if (selectedSquare) {{
                const {{ row: startR, col: startC }} = selectedSquare;

                if (startR === row && startC === col) {{ // Deselect if clicking same square
                    selectedSquare = null;
                    possibleMoves = [];
                }} else if (clickedPiece && clickedPieceColor === currentPlayer) {{ // Change selection
                    selectedSquare = {{ row, col }};
                    possibleMoves = getLegalMoves(row, col);
                }} else {{ // Attempt to move
                    const isValidDestination = possibleMoves.some(move => move.row === row && move.col === col);
                    if (isValidDestination) {{
                        makeMove(startR, startC, row, col);
                        selectedSquare = null;
                        possibleMoves = [];
                    }} else {{ // Invalid move to a non-highlighted square, deselect
                        selectedSquare = null;
                        possibleMoves = [];
                    }}
                }}
            }} else {{ // No piece selected
                if (clickedPiece && clickedPieceColor === currentPlayer) {{
                    selectedSquare = {{ row, col }};
                    possibleMoves = getLegalMoves(row, col);
                }}
            }}
            drawBoard();
        }}

        document.addEventListener('DOMContentLoaded', () => {{
            initializeBoard();
            drawBoard();
            updateStatus('White to move');
            document.getElementById('chessboard').addEventListener('click', handleSquareClick);
        }});

    </script>
</body>
</html>
"""
    return html_template

if __name__ == "__main__":
    file_name = "chess_game.html"
    html_content = generate_html_content()

    with open(file_name, "w") as f:
        f.write(html_content)

    print(f"ARTIFACT: {file_name}")