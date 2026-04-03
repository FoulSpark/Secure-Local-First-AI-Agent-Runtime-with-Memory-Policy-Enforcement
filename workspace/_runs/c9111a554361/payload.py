<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Chess Game</title>
    <style>
        body {
            font-family: Arial, sans-serif;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            min-height: 100vh;
            margin: 0;
            background-color: #f0f0f0;
        }

        #game-container {
            display: flex;
            flex-direction: column;
            align-items: center;
            background-color: #fff;
            padding: 20px;
            border-radius: 8px;
            box-shadow: 0 0 15px rgba(0, 0, 0, 0.2);
        }

        #status-message {
            margin-bottom: 15px;
            font-size: 1.2em;
            font-weight: bold;
            min-height: 1.5em; /* Prevent layout shift */
            color: #333;
        }

        #chessboard {
            display: grid;
            grid-template-columns: repeat(8, 60px);
            grid-template-rows: repeat(8, 60px);
            border: 2px solid #333;
            box-shadow: 0 0 10px rgba(0, 0, 0, 0.1);
        }

        .square {
            width: 60px;
            height: 60px;
            display: flex;
            justify-content: center;
            align-items: center;
            font-size: 2.5em;
            cursor: pointer;
            user-select: none;
            background-size: cover;
            background-position: center;
        }

        .light {
            background-color: #f0d9b5; /* Light wood color */
        }

        .dark {
            background-color: #b58863; /* Dark wood color */
        }

        .selected {
            background-color: rgba(100, 100, 255, 0.6) !important; /* Blue overlay */
            border: 2px solid #00f;
            box-sizing: border-box;
        }

        .highlight-move {
            background-color: rgba(100, 255, 100, 0.6) !important; /* Green overlay */
            border: 2px solid #0f0;
            box-sizing: border-box;
        }

        /* Piece styling */
        .piece {
            font-size: 45px; /* Adjust size to fit square */
            line-height: 1; /* Adjust line height */
            text-align: center;
            width: 100%;
            height: 100%;
            display: flex;
            justify-content: center;
            align-items: center;
            cursor: grab;
        }

        .white {
            color: #fff; /* White pieces */
            text-shadow: 1px 1px 2px rgba(0,0,0,0.5);
        }

        .black {
            color: #000; /* Black pieces */
            text-shadow: 1px 1px 2px rgba(255,255,255,0.5);
        }

        /* Specific piece unicode characters */
        .wp::before { content: '♙'; } .bp::before { content: '♟'; }
        .wr::before { content: '♖'; } .br::before { content: '♜'; }
        .wn::before { content: '♘'; } .bn::before { content: '♞'; }
        .wb::before { content: '♗'; } .bb::before { content: '♝'; }
        .wq::before { content: '♕'; } .bq::before { content: '♛'; }
        .wk::before { content: '♔'; } .bk::before { content: '♚'; }

        #controls {
            margin-top: 20px;
        }

        #reset-button {
            padding: 10px 20px;
            font-size: 1em;
            cursor: pointer;
            background-color: #4CAF50;
            color: white;
            border: none;
            border-radius: 5px;
            transition: background-color 0.3s ease;
        }

        #reset-button:hover {
            background-color: #45a049;
        }
    </style>
</head>
<body>
    <div id="game-container">
        <h1>Chess Game</h1>
        <div id="status-message"></div>
        <div id="chessboard"></div>
        <div id="controls">
            <button id="reset-button">Reset Game</button>
        </div>
    </div>

    <script>
        const boardElement = document.getElementById('chessboard');
        const statusMessageElement = document.getElementById('status-message');
        const resetButton = document.getElementById('reset-button');

        // Piece codes: 'wp', 'wk', 'bp', 'bk', etc. null for empty
        let board = [];
        let currentTurn = 'white'; // 'white' or 'black'
        let selectedSquare = null; // { row, col } of selected piece
        let legalMoves = []; // Array of { row, col } for current selected piece
        let enPassantTargetSquare = null; // { row, col } for the square a pawn could capture en passant
        let whiteKingMoved = false;
        let blackKingMoved = false;
        let whiteRook1Moved = false; // Queenside rook at (7,0)
        let whiteRook2Moved = false; // Kingside rook at (7,7)
        let blackRook1Moved = false; // Queenside rook at (0,0)
        let blackRook2Moved = false; // Kingside rook at (0,7)
        let inCheck = { white: false, black: false };
        let gameOver = false;

        const initialBoard = [
            ['br', 'bn', 'bb', 'bq', 'bk', 'bb', 'bn', 'br'],
            ['bp', 'bp', 'bp', 'bp', 'bp', 'bp', 'bp', 'bp'],
            [null, null, null, null, null, null, null, null],
            [null, null, null, null, null, null, null, null],
            [null, null, null, null, null, null, null, null],
            [null, null, null, null, null, null, null, null],
            ['wp', 'wp', 'wp', 'wp', 'wp', 'wp', 'wp', 'wp'],
            ['wr', 'wn', 'wb', 'wq', 'wk', 'wb', 'wn', 'wr']
        ];

        function initGame() {
            board = initialBoard.map(row => [...row]); // Deep copy
            currentTurn = 'white';
            selectedSquare = null;
            legalMoves = [];
            enPassantTargetSquare = null;
            whiteKingMoved = false;
            blackKingMoved = false;
            whiteRook1Moved = false;
            whiteRook2Moved = false;
            blackRook1Moved = false;
            blackRook2Moved = false;
            inCheck = { white: false, black: false };
            gameOver = false;
            renderBoard();
            updateStatus();
        }

        function renderBoard() {
            boardElement.innerHTML = '';
            for (let r = 0; r < 8; r++) {
                for (let c = 0; c < 8; c++) {
                    const square = document.createElement('div');
                    square.classList.add('square', ((r + c) % 2 === 0) ? 'light' : 'dark');
                    square.dataset.row = r;
                    square.dataset.col = c;

                    const pieceCode = board[r][c];
                    if (pieceCode) {
                        const pieceDiv = document.createElement('div');
                        pieceDiv.classList.add('piece', pieceCode);
                        pieceDiv.classList.add(pieceCode[0] === 'w' ? 'white' : 'black');
                        square.appendChild(pieceDiv);
                    }

                    if (selectedSquare && selectedSquare.row === r && selectedSquare.col === c) {
                        square.classList.add('selected');
                    }
                    if (legalMoves.some(move => move.row === r && move.col === c)) {
                        square.classList.add('highlight-move');
                    }

                    square.addEventListener('click', handleSquareClick);
                    boardElement.appendChild(square);
                }
            }
        }

        function updateStatus() {
            if (gameOver) {
                statusMessageElement.textContent = `Game Over! ${inCheck[currentTurn] ? (currentTurn === 'white' ? 'Black' : 'White') + ' Wins by Checkmate!' : 'Stalemate!'}`;
                return;
            }
            let message = `${currentTurn === 'white' ? 'White' : 'Black'}'s turn.`;
            if (inCheck[currentTurn]) {
                message += ` ${currentTurn === 'white' ? 'White' : 'Black'} King is in CHECK!`;
            }
            statusMessageElement.textContent = message;
        }

        function getPiece(r, c, boardState = board) {
            if (r < 0 || r >= 8 || c < 0 || c >= 8) return null;
            return boardState[r][c];
        }

        function getPieceColor(r, c, boardState = board) {
            const piece = getPiece(r, c, boardState);
            return piece ? (piece[0] === 'w' ? 'white' : 'black') : null;
        }

        function isOpponent(r, c, color, boardState = board) {
            const pieceColor = getPieceColor(r, c, boardState);
            return pieceColor && pieceColor !== color;
        }

        function isFriendly(r, c, color, boardState = board) {
            const pieceColor = getPieceColor(r, c, boardState);
            return pieceColor && pieceColor === color;
        }

        // Helper to check if a square is attacked by 'attackerColor'
        function isSquareAttacked(targetR, targetC, attackerColor, boardState = board) {
            // Pawn attacks
            const pawnDirection = attackerColor === 'white' ? -1 : 1; // Pawns move 'up' the board for white, 'down' for black
            if (
                isOpponent(targetR + pawnDirection, targetC - 1, attackerColor, boardState) && getPiece(targetR + pawnDirection, targetC - 1, boardState)[1] === 'p' ||
                isOpponent(targetR + pawnDirection, targetC + 1, attackerColor, boardState) && getPiece(targetR + pawnDirection, targetC + 1, boardState)[1] === 'p'
            ) {
                return true;
            }

            // Knight attacks
            const knightMoves = [
                [-2, -1], [-2, 1], [-1, -2], [-1, 2],
                [1, -2], [1, 2], [2, -1], [2, 1]
            ];
            for (const [dr, dc] of knightMoves) {
                const r = targetR + dr;
                const c = targetC + dc;
                if (getPiece(r, c, boardState) === `${attackerColor[0]}n`) return true;
            }

            // Rook/Queen (horizontal/vertical)
            const rookDirections = [[-1, 0], [1, 0], [0, -1], [0, 1]];
            for (const [dr, dc] of rookDirections) {
                for (let i = 1; i < 8; i++) {
                    const r = targetR + dr * i;
                    const c = targetC + dc * i;
                    const piece = getPiece(r, c, boardState);
                    if (!piece) continue;
                    if (piece === `${attackerColor[0]}r` || piece === `${attackerColor[0]}q`) return true;
                    break; // Blocked by any piece
                }
            }

            // Bishop/Queen (diagonal)
            const bishopDirections = [[-1, -1], [-1, 1], [1, -1], [1, 1]];
            for (const [dr, dc] of bishopDirections) {
                for (let i = 1; i < 8; i++) {
                    const r = targetR + dr * i;
                    const c = targetC + dc * i;
                    const piece = getPiece(r, c, boardState);
                    if (!piece) continue;
                    if (piece === `${attackerColor[0]}b` || piece === `${attackerColor[0]}q`) return true;
                    break; // Blocked
                }
            }

            // King attacks (1 square around)
            const kingMoves = [
                [-1, -1], [-1, 0], [-1, 1], [0, -1],
                [0, 1], [1, -1], [1, 0], [1, 1]
            ];
            for (const [dr, dc] of kingMoves) {
                const r = targetR + dr;
                const c = targetC + dc;
                if (getPiece(r, c, boardState) === `${attackerColor[0]}k`) return true;
            }

            return false;
        }

        // Find king's position
        function getKingPosition(color, boardState = board) {
            const kingCode = `${color[0]}k`;
            for (let r = 0; r < 8; r++) {
                for (let c = 0; c < 8; c++) {
                    if (boardState[r][c] === kingCode) {
                        return { r, c };
                    }
                }
            }
            return null; // Should not happen in a valid game
        }

        function isKingInCheck(color, boardState = board) {
            const kingPos = getKingPosition(color, boardState);
            if (!kingPos) return false;
            const opponentColor = color === 'white' ? 'black' : 'white';
            return isSquareAttacked(kingPos.r, kingPos.c, opponentColor, boardState);
        }

        // Generates *all* pseudo-legal moves for a piece, then filters for legality
        function generatePseudoLegalMoves(r, c, boardState = board) {
            const moves = [];
            const piece = getPiece(r, c, boardState);
            if (!piece) return moves;

            const color = piece[0] === 'w' ? 'white' : 'black';
            const opponentColor = color === 'white' ? 'black' : 'white';
            const pieceType = piece[1];

            const addMove = (targetR, targetC, special = {}) => {
                if (targetR >= 0 && targetR < 8 && targetC >= 0 && targetC < 8) {
                    // Cannot capture own piece
                    if (!isFriendly(targetR, targetC, color, boardState)) {
                        moves.push({ row: targetR, col: targetC, ...special });
                    }
                }
            };

            switch (pieceType) {
                case 'p':
                    const direction = color === 'white' ? -1 : 1; // White moves up (row decreases), Black moves down (row increases)
                    const startRow = color === 'white' ? 6 : 1;

                    // Single step forward
                    if (!getPiece(r + direction, c, boardState)) {
                        addMove(r + direction, c);
                        // Double step forward
                        if (r === startRow && !getPiece(r + 2 * direction, c, boardState)) {
                            addMove(r + 2 * direction, c);
                        }
                    }

                    // Captures
                    if (isOpponent(r + direction, c - 1, color, boardState)) addMove(r + direction, c - 1);
                    if (isOpponent(r + direction, c + 1, color, boardState)) addMove(r + direction, c + 1);

                    // En passant
                    if (enPassantTargetSquare &&
                        enPassantTargetSquare.row === r + direction &&
                        (enPassantTargetSquare.col === c - 1 || enPassantTargetSquare.col === c + 1)) {
                        addMove(enPassantTargetSquare.row, enPassantTargetSquare.col, { enPassant: true });
                    }
                    break;

                case 'r': // Rook
                    const rookDirections = [[-1, 0], [1, 0], [0, -1], [0, 1]];
                    for (const [dr, dc] of rookDirections) {
                        for (let i = 1; i < 8; i++) {
                            const targetR = r + dr * i;
                            const targetC = c + dc * i;
                            if (targetR < 0 || targetR >= 8 || targetC < 0 || targetC >= 8) break;
                            if (isFriendly(targetR, targetC, color, boardState)) break; // Blocked by own piece
                            addMove(targetR, targetC);
                            if (isOpponent(targetR, targetC, color, boardState)) break; // Blocked after capture
                        }
                    }
                    break;

                case 'n': // Knight
                    const knightMoves = [
                        [-2, -1], [-2, 1], [-1, -2], [-1, 2],
                        [1, -2], [1, 2], [2, -1], [2, 1]
                    ];
                    for (const [dr, dc] of knightMoves) {
                        addMove(r + dr, c + dc);
                    }
                    break;

                case 'b': // Bishop
                    const bishopDirections = [[-1, -1], [-1, 1], [1, -1], [1, 1]];
                    for (const [dr, dc] of bishopDirections) {
                        for (let i = 1; i < 8; i++) {
                            const targetR = r + dr * i;
                            const targetC = c + dc * i;
                            if (targetR < 0 || targetR >= 8 || targetC < 0 || targetC >= 8) break;
                            if (isFriendly(targetR, targetC, color, boardState)) break; // Blocked by own piece
                            addMove(targetR, targetC);
                            if (isOpponent(targetR, targetC, color, boardState)) break; // Blocked after capture
                        }
                    }
                    break;

                case 'q': // Queen
                    const queenDirections = [
                        [-1, 0], [1, 0], [0, -1], [0, 1], // Rook moves
                        [-1, -1], [-1, 1], [1, -1], [1, 1]  // Bishop moves
                    ];
                    for (const [dr, dc] of queenDirections) {
                        for (let i = 1; i < 8; i++) {
                            const targetR = r + dr * i;
                            const targetC = c + dc * i;
                            if (targetR < 0 || targetR >= 8 || targetC < 0 || targetC >= 8) break;
                            if (isFriendly(targetR, targetC, color, boardState)) break;
                            addMove(targetR, targetC);
                            if (isOpponent(targetR, targetC, color, boardState)) break;
                        }
                    }
                    break;

                case 'k': // King
                    const kingMoves = [
                        [-1, -1], [-1, 0], [-1, 1], [0, -1],
                        [0, 1], [1, -1], [1, 0], [1, 1]
                    ];
                    for (const [dr, dc] of kingMoves) {
                        addMove(r + dr, c + dc);
                    }

                    // Castling
                    if (!isKingInCheck(color, boardState)) {
                        const kingRow = color === 'white' ? 7 : 0;
                        const kingHasMoved = color === 'white' ? whiteKingMoved : blackKingMoved;

                        // Kingside castling (King from e to g, Rook from h to f)
                        if (!kingHasMoved && !getPiece(kingRow, 5, boardState) && !getPiece(kingRow, 6, boardState)) {
                            const rookHasMoved = color === 'white' ? whiteRook2Moved : blackRook2Moved;
                            if (!rookHasMoved && getPiece(kingRow, 7, boardState) === `${color[0]}r` &&
                                !isSquareAttacked(kingRow, 5, opponentColor, boardState) &&
                                !isSquareAttacked(kingRow, 6, opponentColor, boardState)) {
                                addMove(kingRow, 6, { castling: 'kingside' });
                            }
                        }

                        // Queenside castling (King from e to c, Rook from a to d)
                        if (!kingHasMoved && !getPiece(kingRow, 1, boardState) && !getPiece(kingRow, 2, boardState) && !getPiece(kingRow, 3, boardState)) {
                            const rookHasMoved = color === 'white' ? whiteRook1Moved : blackRook1Moved;
                            if (!rookHasMoved && getPiece(kingRow, 0, boardState) === `${color[0]}r` &&
                                !isSquareAttacked(kingRow, 2, opponentColor, boardState) &&
                                !isSquareAttacked(kingRow, 3, opponentColor, boardState)) {
                                addMove(kingRow, 2, { castling: 'queenside' });
                            }
                        }
                    }
                    break;
            }

            return moves;
        }

        // Filters pseudo-legal moves to ensure king is not in check
        function getLegalMoves(r, c) {
            const piece = getPiece(r, c);
            if (!piece || (piece[0] === 'w' ? 'white' : 'black') !== currentTurn) return [];

            const pseudoLegalMoves = generatePseudoLegalMoves(r, c);
            const validMoves = [];

            for (const move of pseudoLegalMoves) {
                const nextBoard = board.map(row => [...row]); // Create a deep copy of the board
                const originalPiece = nextBoard[r][c];
                
                // Apply the move on the temporary board
                nextBoard[r][c] = null;
                nextBoard[move.row][move.col] = originalPiece;

                // Handle en passant capture on temp board
                if (move.enPassant) {
                    const pawnDirection = currentTurn === 'white' ? 1 : -1;
                    nextBoard[move.row + pawnDirection][move.col] = null;
                }
                
                // Handle castling rook move on temp board
                if (move.castling === 'kingside') {
                    const rookR = currentTurn === 'white' ? 7 : 0;
                    nextBoard[rookR][5] = nextBoard[rookR][7];
                    nextBoard[rookR][7] = null;
                } else if (move.castling === 'queenside') {
                    const rookR = currentTurn === 'white' ? 7 : 0;
                    nextBoard[rookR][3] = nextBoard[rookR][0];
                    nextBoard[rookR][0] = null;
                }

                if (!isKingInCheck(currentTurn, nextBoard)) {
                    validMoves.push(move);
                }
            }
            return validMoves;
        }

        function handleSquareClick(event) {
            if (gameOver) return;

            const targetSquare = event.currentTarget;
            const r = parseInt(targetSquare.dataset.row);
            const c = parseInt(targetSquare.dataset.col);
            const clickedPiece = getPiece(r, c);
            const clickedPieceColor = getPieceColor(r, c);

            if (selectedSquare) {
                // A piece is already selected, try to move it
                const move = legalMoves.find(m => m.row === r && m.col === c);

                if (move) {
                    // Valid move
                    makeMove(selectedSquare.row, selectedSquare.col, r, c, move);
                    selectedSquare = null;
                    legalMoves = [];
                    nextTurn();
                } else {
                    // Invalid move or clicked on own piece (to re-select)
                    if (isFriendly(r, c, currentTurn)) {
                        selectedSquare = { row: r, col: c };
                        legalMoves = getLegalMoves(r, c);
                    } else {
                        selectedSquare = null;
                        legalMoves = [];
                    }
                }
            } else {
                // No piece selected, try to select one
                if (clickedPiece && clickedPieceColor === currentTurn) {
                    selectedSquare = { row: r, col: c };
                    legalMoves = getLegalMoves(r, c);
                }
            }
            renderBoard();
            updateStatus();
        }

        function makeMove(fromR, fromC, toR, toC, moveObject) {
            const piece = board[fromR][fromC];
            
            // Update castling rights
            if (piece === 'wk') whiteKingMoved = true;
            if (piece === 'bk') blackKingMoved = true;
            if (piece === 'wr' && fromR === 7 && fromC === 0) whiteRook1Moved = true;
            if (piece === 'wr' && fromR === 7 && fromC === 7) whiteRook2Moved = true;
            if (piece === 'br' && fromR === 0 && fromC === 0) blackRook1Moved = true;
            if (piece === 'br' && fromR === 0 && fromC === 7) blackRook2Moved = true;

            // Handle en passant target square for next turn
            enPassantTargetSquare = null;
            if (piece && piece[1] === 'p' && Math.abs(fromR - toR) === 2) {
                // Pawn moved two squares, set en passant target
                enPassantTargetSquare = { row: (fromR + toR) / 2, col: fromC };
            }

            // Actual piece movement
            board[toR][toC] = piece;
            board[fromR][fromC] = null;

            // Handle special moves
            if (moveObject.enPassant) {
                // Remove the captured pawn at the target square of the pawn being captured
                const pawnDirection = currentTurn === 'white' ? 1 : -1; // If white moved from r-2 to r, captured pawn is at r-1
                board[toR + pawnDirection][toC] = null;
            } else if (moveObject.castling) {
                // Move the rook as well
                const rookR = currentTurn === 'white' ? 7 : 0;
                if (moveObject.castling === 'kingside') { // King moves to (x,6), Rook moves from (x,7) to (x,5)
                    board[rookR][5] = board[rookR][7];
                    board[rookR][7] = null;
                } else if (moveObject.castling === 'queenside') { // King moves to (x,2), Rook moves from (x,0) to (x,3)
                    board[rookR][3] = board[rookR][0];
                    board[rookR][0] = null;
                }
            } else if (piece && piece[1] === 'p' && (toR === 0 || toR === 7)) {
                // Pawn promotion: For simplicity, auto-promote to Queen.
                board[toR][toC] = `${currentTurn[0]}q`;
            }
        }

        function nextTurn() {
            currentTurn = currentTurn === 'white' ? 'black' : 'white';
            checkGameEndConditions();
        }

        function checkGameEndConditions() {
            inCheck.white = isKingInCheck('white');
            inCheck.black = isKingInCheck('black');

            let hasLegalMoves = false;
            for (let r = 0; r < 8; r++) {
                for (let c = 0; c < 8; c++) {
                    const piece = getPiece(r, c);
                    if (piece && (piece[0] === 'w' ? 'white' : 'black') === currentTurn) {
                        if (getLegalMoves(r, c).length > 0) {
                            hasLegalMoves = true;
                            break;
                        }
                    }
                }
                if (hasLegalMoves) break;
            }

            if (!hasLegalMoves) {
                gameOver = true;
                // Status message updated in updateStatus()
            }
            updateStatus();
        }

        resetButton.addEventListener('click', initGame);

        // Initialize the game when the script loads
        initGame();
    </script>
</body>
</html>
"""

with open("index.html", "w") as f:
    f.write(full_html_content)

print("ARTIFACT: index.html")