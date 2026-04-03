import os

html_content = """
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Chess Game</title>
    <style>
        body {
            font-family: Arial, sans-serif;
            display: flex;
            justify-content: center;
            align-items: center;
            min-height: 100vh;
            margin: 0;
            background-color: #333;
            color: #eee;
        }

        #game-container {
            display: flex;
            flex-direction: column;
            align-items: center;
            gap: 20px;
        }

        #chessboard {
            display: grid;
            grid-template-columns: repeat(8, 60px); /* 8 columns, 60px each */
            grid-template-rows: repeat(8, 60px);    /* 8 rows, 60px each */
            border: 2px solid #555;
            box-shadow: 0 0 15px rgba(0, 0, 0, 0.5);
        }

        .square {
            width: 60px;
            height: 60px;
            display: flex;
            justify-content: center;
            align-items: center;
            cursor: pointer;
            user-select: none;
            -webkit-user-select: none;
            -moz-user-select: none;
            -ms-user-select: none;
        }

        .light {
            background-color: #f0d9b5;
        }

        .dark {
            background-color: #b58863;
        }

        .selected {
            background-color: rgba(0, 255, 0, 0.5); /* Greenish highlight for selected piece */
        }

        .highlight-move {
            background-color: rgba(255, 255, 0, 0.5); /* Yellowish highlight for valid moves */
            border: 2px solid #ffcc00; /* Optional: add a border to valid move squares */
            box-sizing: border-box; /* Include padding/border in element's total width and height */
        }
        /* Override specific square colors for highlight if necessary */
        .highlight-move.dark, .highlight-move.light {
            /* Ensures highlight color is consistent regardless of original square color */
            background-color: rgba(255, 255, 0, 0.5);
        }

        .piece {
            cursor: grab;
            font-size: 2.8em; /* Chess piece character size */
            line-height: 1; /* Adjust vertical alignment */
            text-align: center;
            display: flex;
            justify-content: center;
            align-items: center;
            width: 100%;
            height: 100%;
        }

        /* Unicode Chess Pieces colors */
        .white-piece { color: #fff; text-shadow: 1px 1px 2px rgba(0,0,0,0.5); }
        .black-piece { color: #000; text-shadow: 1px 1px 2px rgba(255,255,255,0.5); }


        #status {
            font-size: 1.2em;
            font-weight: bold;
            color: #fff;
            min-height: 2em; /* Prevent layout shift */
            text-align: center;
        }

        #promotion-dialog {
            display: none; /* Hidden by default */
            position: absolute;
            top: 50%;
            left: 50%;
            transform: translate(-50%, -50%);
            background-color: #444;
            border: 2px solid #666;
            padding: 20px;
            z-index: 1000;
            box-shadow: 0 0 20px rgba(0,0,0,0.8);
            flex-direction: column;
            gap: 10px;
            text-align: center;
            border-radius: 8px;
        }

        #promotion-dialog h3 {
            margin: 0 0 10px 0;
            color: #fff;
        }

        #promotion-dialog button {
            background-color: #555;
            color: #fff;
            border: 1px solid #777;
            padding: 10px 15px;
            font-size: 1.5em;
            cursor: pointer;
            transition: background-color 0.2s;
            border-radius: 4px;
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 10px;
        }

        #promotion-dialog button:hover {
            background-color: #777;
        }

        #promotion-dialog button .piece {
            font-size: 1.2em; /* Smaller piece in button */
            width: auto; /* Allow piece to size naturally within flex button */
            height: auto;
        }
    </style>
</head>
<body>
    <div id="game-container">
        <div id="chessboard"></div>
        <div id="status"></div>
    </div>

    <div id="promotion-dialog">
        <h3>Promote Pawn to:</h3>
        <button data-piece-type="Q"><span class="piece white-piece"></span>Queen</button>
        <button data-piece-type="R"><span class="piece white-piece"></span>Rook</button>
        <button data-piece-type="B"><span class="piece white-piece"></span>Bishop</button>
        <button data-piece-type="N"><span class="piece white-piece"></span>Knight</button>
    </div>

    <script>
        // --- Constants ---
        const PIECE_SYMBOLS = {
            'wK': '♔', 'wQ': '♕', 'wR': '♖', 'wB': '♗', 'wN': '♘', 'wP': '♙',
            'bK': '♚', 'bQ': '♛', 'bR': '♜', 'bB': '♝', 'bN': '♞', 'bP': '♟'
        };

        const INITIAL_BOARD_FEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';

        const BOARD_SIZE = 8;

        // --- Game State ---
        let board = []; // 2D array of strings like 'wP', 'bR' or null
        let turn = 'white'; // 'white' or 'black'
        let selectedSquare = null; // {row, col}
        let validMoves = []; // Array of {row, col} for the selected piece
        let castlingRights = { 'wK': true, 'wQ': true, 'bK': true, 'bQ': true };
        let enPassantTarget = null; // {row, col} or null
        let halfMoveClock = 0; // for 50-move rule
        let fullMoveNumber = 1;
        let gameOver = false;

        // --- DOM Elements ---
        const chessboardEl = document.getElementById('chessboard');
        const statusEl = document.getElementById('status');
        const promotionDialog = document.getElementById('promotion-dialog');
        const promotionButtons = document.querySelectorAll('#promotion-dialog button');

        // --- Utility Functions ---
        function getPieceColor(piece) {
            if (!piece) return null;
            return piece[0] === 'w' ? 'white' : 'black';
        }

        function getPieceType(piece) {
            if (!piece) return null;
            return piece[1]; // K, Q, R, B, N, P
        }

        function isEmpty(r, c, currentBoard = board) {
            return currentBoard[r][c] === null;
        }

        function isOpponent(r, c, color, currentBoard = board) {
            const piece = currentBoard[r][c];
            return piece && getPieceColor(piece) !== color;
        }

        function isFriendly(r, c, color, currentBoard = board) {
            const piece = currentBoard[r][c];
            return piece && getPieceColor(piece) === color;
        }

        function isValidCoord(r, c) {
            return r >= 0 && r < BOARD_SIZE && c >= 0 && c < BOARD_SIZE;
        }

        function cloneBoard(currentBoard) {
            return currentBoard.map(row => [...row]);
        }

        function findKing(color, currentBoard = board) {
            const kingPiece = (color === 'white') ? 'wK' : 'bK';
            for (let r = 0; r < BOARD_SIZE; r++) {
                for (let c = 0; c < BOARD_SIZE; c++) {
                    if (currentBoard[r][c] === kingPiece) {
                        return { row: r, col: c };
                    }
                }
            }
            return null; // Should not happen in a valid game after init
        }

        // --- FEN Parser (Simplified for initial setup only) ---
        function loadFen(fen) {
            const parts = fen.split(' ');
            const boardFen = parts[0];
            turn = (parts[1] === 'w') ? 'white' : 'black';
            const cr = parts[2];
            castlingRights = {
                'wK': cr.includes('K'),
                'wQ': cr.includes('Q'),
                'bK': cr.includes('k'),
                'bQ': cr.includes('q')
            };
            enPassantTarget = parts[3] !== '-' ? algebraicToCoord(parts[3]) : null;
            halfMoveClock = parseInt(parts[4], 10);
            fullMoveNumber = parseInt(parts[5], 10);

            board = Array(BOARD_SIZE).fill(null).map(() => Array(BOARD_SIZE).fill(null));
            let r = 0, c = 0;
            for (const char of boardFen) {
                if (char === '/') {
                    r++;
                    c = 0;
                } else if (/\d/.test(char)) {
                    c += parseInt(char, 10);
                } else {
                    const colorPrefix = (char === char.toUpperCase()) ? 'w' : 'b';
                    board[r][c] = colorPrefix + char.toUpperCase();
                    c++;
                }
            }
        }

        function algebraicToCoord(algebraic) {
            if (!algebraic || algebraic.length !== 2) return null;
            const col = algebraic.charCodeAt(0) - 'a'.charCodeAt(0);
            const row = BOARD_SIZE - parseInt(algebraic[1], 10);
            if (!isValidCoord(row, col)) return null;
            return { row, col };
        }

        // --- Board Rendering ---
        function drawBoard() {
            chessboardEl.innerHTML = ''; // Clear existing board
            
            for (let r = 0; r < BOARD_SIZE; r++) {
                for (let c = 0; c < BOARD_SIZE; c++) {
                    const squareEl = document.createElement('div');
                    squareEl.classList.add('square');
                    squareEl.classList.add(((r + c) % 2 === 0) ? 'light' : 'dark');
                    squareEl.dataset.row = r;
                    squareEl.dataset.col = c;

                    const piece = board[r][c];
                    if (piece) {
                        const pieceEl = document.createElement('div');
                        pieceEl.classList.add('piece');
                        pieceEl.classList.add(getPieceColor(piece) === 'white' ? 'white-piece' : 'black-piece');
                        pieceEl.innerHTML = PIECE_SYMBOLS[piece];
                        squareEl.appendChild(pieceEl);
                    }

                    // Add highlights
                    if (selectedSquare && selectedSquare.row === r && selectedSquare.col === c) {
                        squareEl.classList.add('selected');
                    } else if (validMoves.some(m => m.row === r && m.col === c)) {
                        squareEl.classList.add('highlight-move');
                    }

                    squareEl.addEventListener('click', handleSquareClick);
                    chessboardEl.appendChild(squareEl);
                }
            }
            updateStatus();
        }

        function updateStatus(message = null) {
            let statusText = '';
            if (gameOver) {
                statusText = message;
            } else {
                statusText = `${turn.charAt(0).toUpperCase() + turn.slice(1)} to move.`;
                if (isKingInCheck(turn)) {
                    statusText += ` ${turn.charAt(0).toUpperCase() + turn.slice(1)} is in Check!`;
                }
            }
            statusEl.textContent = statusText;
        }

        // --- Move Generation (Pseudo-Legal - does not check king safety) ---
        function getPseudoLegalMoves(fromR, fromC, currentBoard, color) {
            const piece = currentBoard[fromR][fromC];
            if (!piece || getPieceColor(piece) !== color) return []; // Only generate moves for current player's pieces

            const pieceType = getPieceType(piece);
            const moves = [];

            // Helper for sliding pieces (Rook, Bishop, Queen)
            function addSlidingMoves(dr, dc) {
                for (let i = 1; i < BOARD_SIZE; i++) {
                    const r = fromR + dr * i;
                    const c = fromC + dc * i;
                    if (!isValidCoord(r, c)) break;
                    if (isEmpty(r, c, currentBoard)) {
                        moves.push({ row: r, col: c });
                    } else if (isOpponent(r, c, color, currentBoard)) {
                        moves.push({ row: r, col: c });
                        break; // Stop after capturing
                    } else { // Friendly piece
                        break;
                    }
                }
            }

            switch (pieceType) {
                case 'P':
                    const direction = (color === 'white') ? -1 : 1; // White moves up (row--), Black moves down (row++)
                    const startRank = (color === 'white') ? 6 : 1;

                    // Forward 1
                    if (isValidCoord(fromR + direction, fromC) && isEmpty(fromR + direction, fromC, currentBoard)) {
                        moves.push({ row: fromR + direction, col: fromC });
                        // Forward 2
                        if (fromR === startRank && isEmpty(fromR + 2 * direction, fromC, currentBoard)) {
                            moves.push({ row: fromR + 2 * direction, col: fromC, isDoublePawnMove: true });
                        }
                    }
                    // Captures
                    [-1, 1].forEach(dc => {
                        const targetR = fromR + direction;
                        const targetC = fromC + dc;
                        if (isValidCoord(targetR, targetC) && isOpponent(targetR, targetC, color, currentBoard)) {
                            moves.push({ row: targetR, col: targetC });
                        }
                    });
                    // En Passant
                    if (enPassantTarget) {
                        const targetR = fromR + direction;
                        if (targetR === enPassantTarget.row && fromC - 1 === enPassantTarget.col) { // Left en passant
                             moves.push({ row: targetR, col: enPassantTarget.col, isEnPassant: true });
                        } else if (targetR === enPassantTarget.row && fromC + 1 === enPassantTarget.col) { // Right en passant
                             moves.push({ row: targetR, col: enPassantTarget.col, isEnPassant: true });
                        }
                    }
                    break;

                case 'N':
                    const knightMoves = [
                        { dr: -2, dc: -1 }, { dr: -2, dc: 1 }, { dr: -1, dc: -2 }, { dr: -1, dc: 2 },
                        { dr: 1, dc: -2 }, { dr: 1, dc: 2 }, { dr: 2, dc: -1 }, { dr: 2, dc: 1 }
                    ];
                    knightMoves.forEach(move => {
                        const r = fromR + move.dr;
                        const c = fromC + move.dc;
                        if (isValidCoord(r, c) && !isFriendly(r, c, color, currentBoard)) {
                            moves.push({ row: r, col: c });
                        }
                    });
                    break;

                case 'B':
                    addSlidingMoves(-1, -1); addSlidingMoves(-1, 1); addSlidingMoves(1, -1); addSlidingMoves(1, 1);
                    break;

                case 'R':
                    addSlidingMoves(-1, 0); addSlidingMoves(1, 0); addSlidingMoves(0, -1); addSlidingMoves(0, 1);
                    break;

                case 'Q':
                    // Rook moves
                    addSlidingMoves(-1, 0); addSlidingMoves(1, 0); addSlidingMoves(0, -1); addSlidingMoves(0, 1);
                    // Bishop moves
                    addSlidingMoves(-1, -1); addSlidingMoves(-1, 1); addSlidingMoves(1, -1); addSlidingMoves(1, 1);
                    break;

                case 'K':
                    const kingMoves = [
                        { dr: -1, dc: -1 }, { dr: -1, dc: 0 }, { dr: -1, dc: 1 },
                        { dr: 0, dc: -1 }, { dr: 0, dc: 1 },
                        { dr: 1, dc: -1 }, { dr: 1, dc: 0 }, { dr: 1, dc: 1 }
                    ];
                    kingMoves.forEach(move => {
                        const r = fromR + move.dr;
                        const c = fromC + move.dc;
                        if (isValidCoord(r, c) && !isFriendly(r, c, color, currentBoard)) {
                            moves.push({ row: r, col: c });
                        }
                    });

                    // Castling
                    const kingStartRow = (color === 'white') ? 7 : 0;
                    const kingStartCol = 4;
                    const opponentColor = (color === 'white') ? 'black' : 'white';

                    if (fromR === kingStartRow && fromC === kingStartCol && !isKingInCheck(color, currentBoard)) {
                        // Kingside Castling
                        if (((color === 'white' && castlingRights.wK) || (color === 'black' && castlingRights.bK)) &&
                            isEmpty(kingStartRow, 5, currentBoard) && isEmpty(kingStartRow, 6, currentBoard) &&
                            currentBoard[kingStartRow][7] === (color === 'white' ? 'wR' : 'bR')) {
                            if (!isSquareAttacked(kingStartRow, kingStartCol, opponentColor, currentBoard) && // King's current square not attacked
                                !isSquareAttacked(kingStartRow, 5, opponentColor, currentBoard) && // Square king passes through not attacked
                                !isSquareAttacked(kingStartRow, 6, opponentColor, currentBoard)) { // Square king lands on not attacked
                                moves.push({ row: kingStartRow, col: 6, isCastling: true, rookFrom: {row: kingStartRow, col: 7}, rookTo: {row: kingStartRow, col: 5} });
                            }
                        }
                        // Queenside Castling
                        if (((color === 'white' && castlingRights.wQ) || (color === 'black' && castlingRights.bQ)) &&
                            isEmpty(kingStartRow, 3, currentBoard) && isEmpty(kingStartRow, 2, currentBoard) && isEmpty(kingStartRow, 1, currentBoard) &&
                            currentBoard[kingStartRow][0] === (color === 'white' ? 'wR' : 'bR')) {
                            if (!isSquareAttacked(kingStartRow, kingStartCol, opponentColor, currentBoard) && // King's current square not attacked
                                !isSquareAttacked(kingStartRow, 3, opponentColor, currentBoard) && // Square king passes through not attacked
                                !isSquareAttacked(kingStartRow, 2, opponentColor, currentBoard)) { // Square king lands on not attacked
                                moves.push({ row: kingStartRow, col: 2, isCastling: true, rookFrom: {row: kingStartRow, col: 0}, rookTo: {row: kingStartRow, col: 3} });
                            }
                        }
                    }
                    break;
            }
            return moves;
        }

        // --- King Safety & Legality ---
        function isSquareAttacked(targetR, targetC, attackerColor, currentBoard) {
            const opponentPiecePrefix = (attackerColor === 'white') ? 'w' : 'b';

            // Check for Pawn attacks
            const pawnDirection = (attackerColor === 'white') ? -1 : 1; // Pawns attack "forward" diagonally
            if (isValidCoord(targetR + pawnDirection, targetC - 1) && currentBoard[targetR + pawnDirection][targetC - 1] === opponentPiecePrefix + 'P') return true;
            if (isValidCoord(targetR + pawnDirection, targetC + 1) && currentBoard[targetR + pawnDirection][targetC + 1] === opponentPiecePrefix + 'P') return true;

            // Check for Knight attacks
            const knightMoves = [
                { dr: -2, dc: -1 }, { dr: -2, dc: 1 }, { dr: -1, dc: -2 }, { dr: -1, dc: 2 },
                { dr: 1, dc: -2 }, { dr: 1, dc: 2 }, { dr: 2, dc: -1 }, { dr: 2, dc: 1 }
            ];
            for (const move of knightMoves) {
                const r = targetR + move.dr;
                const c = targetC + move.dc;
                if (isValidCoord(r, c) && currentBoard[r][c] === opponentPiecePrefix + 'N') return true;
            }

            // Check for King attacks (King can attack adjacent squares)
            const kingMoves = [
                { dr: -1, dc: -1 }, { dr: -1, dc: 0 }, { dr: -1, dc: 1 },
                { dr: 0, dc: -1 }, { dr: 0, dc: 1 },
                { dr: 1, dc: -1 }, { dr: 1, dc: 0 }, { dr: 1, dc: 1 }
            ];
            for (const move of kingMoves) {
                const r = targetR + move.dr;
                const c = targetC + move.dc;
                if (isValidCoord(r, c) && currentBoard[r][c] === opponentPiecePrefix + 'K') return true;
            }

            // Check for Sliding Piece attacks (Rook, Bishop, Queen)
            const directions = [
                { dr: -1, dc: 0 }, { dr: 1, dc: 0 }, { dr: 0, dc: -1 }, { dr: 0, dc: 1 }, // Rook/Queen - straight
                { dr: -1, dc: -1 }, { dr: -1, dc: 1 }, { dr: 1, dc: -1 }, { dr: 1, dc: 1 }  // Bishop/Queen - diagonal
            ];

            for (const dir of directions) {
                for (let i = 1; i < BOARD_SIZE; i++) {
                    const r = targetR + dir.dr * i;
                    const c = targetC + dir.dc * i;

                    if (!isValidCoord(r, c)) break;
                    const piece = currentBoard[r][c];

                    if (piece) {
                        if (getPieceColor(piece) === attackerColor) {
                            const type = getPieceType(piece);
                            // Check if it's a rook/queen attacking horizontally/vertically
                            if ((dir.dr === 0 || dir.dc === 0) && (type === 'R' || type === 'Q')) return true;
                            // Check if it's a bishop/queen attacking diagonally
                            if ((dir.dr !== 0 && dir.dc !== 0) && (type === 'B' || type === 'Q')) return true;
                        }
                        break; // Blocked by any piece (friendly or opponent)
                    }
                }
            }
            return false;
        }


        function isKingInCheck(color, currentBoard = board) {
            const kingPos = findKing(color, currentBoard);
            if (!kingPos) return false; // King not found, should not happen

            const attackerColor = (color === 'white') ? 'black' : 'white';
            return isSquareAttacked(kingPos.row, kingPos.col, attackerColor, currentBoard);
        }

        function getLegalMoves(fromR, fromC, color, currentBoard = board) {
            const pseudoMoves = getPseudoLegalMoves(fromR, fromC, currentBoard, color);
            const legalMoves = [];

            for (const move of pseudoMoves) {
                const tempBoard = cloneBoard(currentBoard);
                const originalPiece = tempBoard[fromR][fromC];
                
                // Simulate the move
                tempBoard[move.row][move.col] = originalPiece;
                tempBoard[fromR][fromC] = null;

                // Special handling for En Passant in simulation (remove captured pawn)
                if (move.isEnPassant) {
                    const capturedPawnRow = fromR; // The captured pawn is on the same row as the attacking pawn
                    const capturedPawnCol = move.col; // And same column as the destination square
                    tempBoard[capturedPawnRow][capturedPawnCol] = null;
                }

                // Special handling for Castling in simulation (move rook)
                if (move.isCastling) {
                    const rookPiece = tempBoard[move.rookFrom.row][move.rookFrom.col];
                    tempBoard[move.rookTo.row][move.rookTo.col] = rookPiece;
                    tempBoard[move.rookFrom.row][move.rookFrom.col] = null;
                }

                if (!isKingInCheck(color, tempBoard)) {
                    legalMoves.push(move);
                }
            }
            return legalMoves;
        }

        function getAllLegalMovesForPlayer(color, currentBoard = board) {
            const allMoves = [];
            for (let r = 0; r < BOARD_SIZE; r++) {
                for (let c = 0; c < BOARD_SIZE; c++) {
                    const piece = currentBoard[r][c];
                    if (piece && getPieceColor(piece) === color) {
                        const moves = getLegalMoves(r, c, color, currentBoard);
                        moves.forEach(move => allMoves.push({ from: { row: r, col: c }, to: move }));
                    }
                }
            }
            return allMoves;
        }

        // --- Game Logic ---
        function initGame() {
            loadFen(INITIAL_BOARD_FEN);
            drawBoard();
            updateStatus();
            gameOver = false;
        }

        function handleSquareClick(event) {
            if (gameOver) return;

            const targetSquareEl = event.currentTarget;
            const clickedRow = parseInt(targetSquareEl.dataset.row);
            const clickedCol = parseInt(targetSquareEl.dataset.col);
            const clickedPiece = board[clickedRow][clickedCol];

            // If a piece is currently selected
            if (selectedSquare) {
                // Find the specific valid move object that matches the clicked destination
                const matchingMove = validMoves.find(move => move.row === clickedRow && move.col === clickedCol);
                const isValid = !!matchingMove;

                if (isValid) {
                    // Check for pawn promotion (only if it's a pawn moving to the last rank)
                    const pieceToMove = board[selectedSquare.row][selectedSquare.col];
                    if (getPieceType(pieceToMove) === 'P' &&
                        ((getPieceColor(pieceToMove) === 'white' && clickedRow === 0) ||
                         (getPieceColor(pieceToMove) === 'black' && clickedRow === 7))) {
                        // If promotion, show dialog and defer move
                        showPromotionDialog(selectedSquare, matchingMove); // Pass the matching move data
                        return; // Exit, move will be made after promotion selection
                    }

                    // Normal move or special move (castling, en passant)
                    makeMove(selectedSquare.row, selectedSquare.col, clickedRow, clickedCol, matchingMove);
                    selectedSquare = null;
                    validMoves = [];
                    endTurn();
                } else {
                    // If clicked on own piece, change selection
                    if (clickedPiece && isFriendly(clickedRow, clickedCol, turn)) {
                        selectedSquare = { row: clickedRow, col: clickedCol };
                        validMoves = getLegalMoves(clickedRow, clickedCol, turn);
                    } else { // Clicked elsewhere or on opponent's piece, deselect
                        selectedSquare = null;
                        validMoves = [];
                    }
                    drawBoard(); // Redraw to update selection/highlights
                }
            } else {
                // No piece selected, try to select one
                if (clickedPiece && isFriendly(clickedRow, clickedCol, turn)) {
                    selectedSquare = { row: clickedRow, col: clickedCol };
                    validMoves = getLegalMoves(clickedRow, clickedCol, turn);
                    drawBoard(); // Redraw to show selected piece and valid moves
                }
            }
        }

        function makeMove(fromR, fromC, toR, toC, moveData = {}) {
            const movingPiece = board[fromR][fromC];
            const pieceColor = getPieceColor(movingPiece);
            const pieceType = getPieceType(movingPiece);
            const capturedPiece = board[toR][toC]; // Piece on target square BEFORE move

            // Reset en passant target for the NEXT turn
            enPassantTarget = null;

            // Update half-move clock
            if (pieceType === 'P' || capturedPiece || moveData.isEnPassant) { // En passant is also a capture
                halfMoveClock = 0;
            } else {
                halfMoveClock++;
            }

            // Handle En Passant Capture
            if (moveData.isEnPassant) {
                const capturedPawnRow = fromR; 
                const capturedPawnCol = toC; 
                board[capturedPawnRow][capturedPawnCol] = null; // Remove the actually captured pawn
            }

            // Move the piece
            board[toR][toC] = moveData.promotedPieceType ? (pieceColor === 'white' ? 'w' : 'b') + moveData.promotedPieceType : movingPiece;
            board[fromR][fromC] = null;

            // Handle Castling Move (move rook)
            if (moveData.isCastling) {
                const rookPiece = board[moveData.rookFrom.row][moveData.rookFrom.col];
                board[moveData.rookTo.row][moveData.rookTo.col] = rookPiece;
                board[moveData.rookFrom.row][moveData.rookFrom.col] = null;
            }

            // Update Castling Rights
            // If king moves, lose all castling rights for that color
            if (pieceType === 'K') {
                if (pieceColor === 'white') {
                    castlingRights.wK = false;
                    castlingRights.wQ = false;
                } else {
                    castlingRights.bK = false;
                    castlingRights.bQ = false;
                }
            }
            // If rook moves, lose castling rights for that specific rook
            if (pieceType === 'R') {
                if (pieceColor === 'white') {
                    if (fromR === 7 && fromC === 0) castlingRights.wQ = false; // White Queenside Rook moved
                    if (fromR === 7 && fromC === 7) castlingRights.wK = false; // White Kingside Rook moved
                } else {
                    if (fromR === 0 && fromC === 0) castlingRights.bQ = false; // Black Queenside Rook moved
                    if (fromR === 0 && fromC === 7) castlingRights.bK = false; // Black Kingside Rook moved
                }
            }
            // If a rook is captured, remove castling rights for that side
            // Check original piece on target square before move
            if (capturedPiece) {
                if (capturedPiece === 'wR') { // A white rook was captured
                    if (toR === 7 && toC === 0) castlingRights.wQ = false;
                    if (toR === 7 && toC === 7) castlingRights.wK = false;
                } else if (capturedPiece === 'bR') { // A black rook was captured
                    if (toR === 0 && toC === 0) castlingRights.bQ = false;
                    if (toR === 0 && toC === 7) castlingRights.bK = false;
                }
            }


            // Set new en passant target if a pawn moved two squares
            if (pieceType === 'P' && moveData.isDoublePawnMove) {
                enPassantTarget = { row: (fromR + toR) / 2, col: fromC };
            }

            if (turn === 'black') {
                fullMoveNumber++;
            }
        }

        function endTurn() {
            turn = (turn === 'white') ? 'black' : 'white';
            selectedSquare = null;
            validMoves = [];
            drawBoard();
            checkGameEnd();
        }

        function checkGameEnd() {
            const opponentColor = (turn === 'white') ? 'black' : 'white';
            const currentKingInCheck = isKingInCheck(turn);
            const allLegalMoves = getAllLegalMovesForPlayer(turn);

            if (allLegalMoves.length === 0) {
                gameOver = true;
                if (currentKingInCheck) {
                    updateStatus(`Checkmate! ${opponentColor.charAt(0).toUpperCase() + opponentColor.slice(1)} wins!`);
                } else {
                    updateStatus('Stalemate! It\'s a draw.');
                }
                return;
            }

            // 50-move rule (100 half-moves)
            if (halfMoveClock >= 100) {
                gameOver = true;
                updateStatus('Draw by 50-move rule.');
                return;
            }

            // Three-fold repetition is omitted for minimalism.
        }

        // --- Pawn Promotion ---
        let promotionPawnSquare = null;
        let promotionMoveData = null; // Store the move data for promotion

        function showPromotionDialog(pawnSq, moveData) {
            promotionPawnSquare = pawnSq;
            promotionMoveData = moveData; // Store the move data, including target square
            
            // Adjust button piece symbols based on the current turn's color
            promotionButtons.forEach(button => {
                const pieceType = button.dataset.pieceType;
                const pieceEl = button.querySelector('.piece');
                if (turn === 'white') {
                    pieceEl.classList.remove('black-piece');
                    pieceEl.classList.add('white-piece');
                    pieceEl.innerHTML = PIECE_SYMBOLS['w' + pieceType];
                } else {
                    pieceEl.classList.remove('white-piece');
                    pieceEl.classList.add('black-piece');
                    pieceEl.innerHTML = PIECE_SYMBOLS['b' + pieceType];
                }
            });

            promotionDialog.style.display = 'flex';
        }

        function handlePromotionSelection(event) {
            const pieceType = event.currentTarget.dataset.pieceType; // 'Q', 'R', 'B', 'N'
            if (!pieceType || !promotionPawnSquare || !promotionMoveData) return;

            // Update moveData with the selected promoted piece type
            promotionMoveData.promotedPieceType = pieceType;

            // Pass the original from square, target square from moveData, and updated moveData to makeMove
            makeMove(promotionPawnSquare.row, promotionPawnSquare.col, promotionMoveData.row, promotionMoveData.col, promotionMoveData);
            
            promotionDialog.style.display = 'none';
            promotionPawnSquare = null;
            promotionMoveData = null;
            endTurn();
        }

        // --- Event Listeners ---
        promotionButtons.forEach(button => {
            button.addEventListener('click', handlePromotionSelection);
        });

        // --- Initialize Game ---
        document.addEventListener('DOMContentLoaded', initGame);
    </script>
</body>
</html>
"""

# Define the output file path
output_file_path = "chess_game.html"

# Write the HTML content to the file
with open(output_file_path, "w", encoding="utf-8") as f:
    f.write(html_content)

# Print the artifact path as required
print(f"ARTIFACT: workspace/{output_file_path}")
"""