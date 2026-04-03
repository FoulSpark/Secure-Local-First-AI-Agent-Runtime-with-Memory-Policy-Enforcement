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
        .game-container {
            display: flex;
            flex-direction: column;
            align-items: center;
            background-color: #fff;
            padding: 20px;
            border-radius: 8px;
            box-shadow: 0 4px 8px rgba(0,0,0,0.1);
        }
        #chessboard {
            display: grid;
            grid-template-columns: repeat(8, 60px);
            grid-template-rows: repeat(8, 60px);
            width: 480px; /* 8 * 60px */
            height: 480px; /* 8 * 60px */
            border: 2px solid #333;
            box-shadow: 0 0 10px rgba(0,0,0,0.2);
        }
        .square {
            width: 60px;
            height: 60px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 40px; /* Adjust size for unicode pieces */
            cursor: pointer;
            user-select: none;
            position: relative;
        }
        .light {
            background-color: #f0d9b5;
        }
        .dark {
            background-color: #b58863;
        }
        .piece {
            cursor: grab;
            z-index: 1; /* Ensure piece is above highlight */
            line-height: 1; /* Center unicode characters better */
            text-shadow: 1px 1px 2px rgba(0,0,0,0.3); /* Add some depth */
        }
        .white-piece {
            color: #eee;
            text-shadow: 1px 1px 2px rgba(0,0,0,0.5);
        }
        .black-piece {
            color: #333;
            text-shadow: 1px 1px 2px rgba(255,255,255,0.5);
        }
        .selected {
            background-color: rgba(100, 150, 255, 0.7); /* Blue highlight for selected piece */
        }
        .valid-move {
            background-color: rgba(120, 255, 120, 0.7); /* Green highlight for valid moves */
        }
        .possible-capture {
            box-shadow: inset 0 0 0 4px rgba(255, 0, 0, 0.5);
        }
        .check-highlight {
            background-color: rgba(255, 50, 50, 0.7); /* Red highlight for king in check */
        }
        #game-status {
            margin: 20px 0;
            font-size: 24px;
            font-weight: bold;
            color: #333;
        }
        #turn-indicator {
            margin-bottom: 10px;
            font-size: 20px;
            color: #555;
        }
        button {
            padding: 10px 20px;
            font-size: 16px;
            margin-top: 20px;
            cursor: pointer;
            background-color: #007bff;
            color: white;
            border: none;
            border-radius: 5px;
            transition: background-color 0.2s;
        }
        button:hover {
            background-color: #0056b3;
        }
    </style>
</head>
<body>
    <div class="game-container">
        <div id="turn-indicator">White's Turn</div>
        <div id="game-status"></div>
        <div id="chessboard"></div>
        <button id="reset-button">Reset Game</button>
    </div>

    <script>
        const chessboardElement = document.getElementById('chessboard');
        const gameStatusElement = document.getElementById('game-status');
        const turnIndicatorElement = document.getElementById('turn-indicator');
        const resetButton = document.getElementById('reset-button');

        const PIECES = {
            'K': '&#9812;', 'Q': '&#9813;', 'R': '&#9814;', 'B': '&#9815;', 'N': '&#9816;', 'P': '&#9817;',
            'k': '&#9818;', 'q': '&#9819;', 'r': '&#9820;', 'b': '&#9821;', 'n': '&#9822;', 'p': '&#9823;'
        };

        // Board representation: 8x8 array. Uppercase for White, lowercase for Black.
        let board;
        let selectedPiece = null; // {row, col, piece}
        let currentPlayer = 'white'; // 'white' or 'black'
        let whiteKingPos = {row: 7, col: 4};
        let blackKingPos = {row: 0, col: 4};
        let castlingRights = {
            white: {kingMoved: false, rookARoved: false, rookHRoved: false},
            black: {kingMoved: false, rookARoved: false, rookHRoved: false}
        };
        let enPassantTarget = null; // {row, col} if a pawn just moved two squares
        let gameOver = false;

        const initialBoard = [
            ['r', 'n', 'b', 'q', 'k', 'b', 'n', 'r'],
            ['p', 'p', 'p', 'p', 'p', 'p', 'p', 'p'],
            [null, null, null, null, null, null, null, null],
            [null, null, null, null, null, null, null, null],
            [null, null, null, null, null, null, null, null],
            [null, null, null, null, null, null, null, null],
            ['P', 'P', 'P', 'P', 'P', 'P', 'P', 'P'],
            ['R', 'N', 'B', 'Q', 'K', 'B', 'N', 'R']
        ];

        function initGame() {
            board = JSON.parse(JSON.stringify(initialBoard)); // Deep copy
            selectedPiece = null;
            currentPlayer = 'white';
            whiteKingPos = {row: 7, col: 4};
            blackKingPos = {row: 0, col: 4};
            castlingRights = {
                white: {kingMoved: false, rookARoved: false, rookHRoved: false},
                black: {kingMoved: false, rookARoved: false, rookHRoved: false}
            };
            enPassantTarget = null;
            gameOver = false;
            gameStatusElement.textContent = '';
            updateTurnIndicator();
            renderBoard();
        }

        function renderBoard() {
            chessboardElement.innerHTML = ''; // Clear existing board
            for (let r = 0; r < 8; r++) {
                for (let c = 0; c < 8; c++) {
                    const square = document.createElement('div');
                    square.classList.add('square');
                    square.classList.add((r + c) % 2 === 0 ? 'light' : 'dark');
                    square.dataset.row = r;
                    square.dataset.col = c;

                    const piece = board[r][c];
                    if (piece) {
                        const pieceElement = document.createElement('span');
                        pieceElement.innerHTML = PIECES[piece];
                        pieceElement.classList.add('piece');
                        pieceElement.classList.add(isWhite(piece) ? 'white-piece' : 'black-piece');
                        square.appendChild(pieceElement);
                    }
                    chessboardElement.appendChild(square);
                }
            }
            highlightCheck();
        }

        function isWhite(piece) {
            return piece === piece.toUpperCase();
        }

        function getPieceColor(piece) {
            if (!piece) return null;
            return isWhite(piece) ? 'white' : 'black';
        }

        function updateTurnIndicator() {
            turnIndicatorElement.textContent = `${currentPlayer === 'white' ? 'White' : 'Black'}'s Turn`;
        }

        function highlightCheck() {
            // Remove all previous check highlights
            document.querySelectorAll('.check-highlight').forEach(el => el.classList.remove('check-highlight'));

            const kingPos = currentPlayer === 'white' ? whiteKingPos : blackKingPos;
            const kingColor = currentPlayer;

            if (isKingInCheck(kingPos.row, kingPos.col, kingColor)) {
                const kingSquare = document.querySelector(`.square[data-row="${kingPos.row}"][data-col="${kingPos.col}"]`);
                if (kingSquare) {
                    kingSquare.classList.add('check-highlight');
                }
            }
        }


        // --- Move Logic ---

        // Helper: Check if a position is on the board
        function isValidPos(r, c) {
            return r >= 0 && r < 8 && c >= 0 && c < 8;
        }

        // Helper: Get piece at position
        function getPieceAt(r, c) {
            if (!isValidPos(r, c)) return null;
            return board[r][c];
        }

        // Returns true if moving a piece from (startR, startC) to (endR, endC) would put 'color's king in check.
        // This simulates the move and then checks for check.
        function wouldMovePutKingInCheck(startR, startC, endR, endC, color) {
            const originalBoard = JSON.parse(JSON.stringify(board)); // Deep copy to simulate
            const originalEnPassantTarget = enPassantTarget;
            const originalCastlingRights = JSON.parse(JSON.stringify(castlingRights));

            const pieceToMove = board[startR][startC];
            const capturedPiece = board[endR][endC]; // For en passant check

            // Simulate the move
            board[endR][endC] = pieceToMove;
            board[startR][startC] = null;

            // Handle en passant capture during simulation
            if (pieceToMove.toUpperCase() === 'P' && Math.abs(startC - endC) === 1 && capturedPiece === null && originalEnPassantTarget && endR === originalEnPassantTarget.row && endC === originalEnPassantTarget.col) {
                const pawnRow = color === 'white' ? endR + 1 : endR - 1;
                board[pawnRow][endC] = null; // Remove the en-passant captured pawn
            }

            let kingCurrentPos;
            if (pieceToMove.toUpperCase() === 'K') {
                kingCurrentPos = {row: endR, col: endC}; // King moved
            } else {
                kingCurrentPos = color === 'white' ? whiteKingPos : blackKingPos;
            }

            const inCheck = isKingInCheck(kingCurrentPos.row, kingCurrentPos.col, color);

            // Revert board to original state
            board = originalBoard;
            enPassantTarget = originalEnPassantTarget;
            castlingRights = originalCastlingRights;

            return inCheck;
        }


        // Checks if the king of the given color at (kingR, kingC) is currently in check
        function isKingInCheck(kingR, kingC, kingColor) {
            // Check all squares for opponent pieces that can attack the king
            const opponentColor = kingColor === 'white' ? 'black' : 'white';

            for (let r = 0; r < 8; r++) {
                for (let c = 0; c < 8; c++) {
                    const piece = board[r][c];
                    if (piece && getPieceColor(piece) === opponentColor) {
                        const validMoves = getPseudoLegalMoves(r, c, piece);
                        // Filter out en passant moves where the piece itself is the target,
                        // as getPseudoLegalMoves marks it as such. For checking if an opponent's pawn attacks,
                        // we need to consider if it could capture the king.
                        if (piece.toUpperCase() === 'P') {
                            const pawnDirection = getPieceColor(piece) === 'white' ? -1 : 1;
                            if (validMoves.some(move => move.row === kingR && move.col === kingC && (move.row === r + pawnDirection && Math.abs(move.col - c) === 1))) {
                                return true;
                            }
                        } else {
                            if (validMoves.some(move => move.row === kingR && move.col === kingC)) {
                                return true;
                            }
                        }
                    }
                }
            }
            return false;
        }


        // Generates all possible moves for a piece without considering if it puts own king in check.
        // Used for both highlighting and check detection.
        function getPseudoLegalMoves(r, c, piece) {
            const moves = [];
            const pieceType = piece.toUpperCase();
            const color = getPieceColor(piece);
            const opponentColor = color === 'white' ? 'black' : 'white';

            const addMove = (targetR, targetC) => {
                if (isValidPos(targetR, targetC)) {
                    const targetPiece = getPieceAt(targetR, targetC);
                    if (targetPiece === null || getPieceColor(targetPiece) === opponentColor) {
                        moves.push({row: targetR, col: targetC});
                    }
                }
            };

            const addSlidingMoves = (dr, dc) => {
                for (let i = 1; i < 8; i++) {
                    const targetR = r + dr * i;
                    const targetC = c + dc * i;
                    if (!isValidPos(targetR, targetC)) break;

                    const targetPiece = getPieceAt(targetR, targetC);
                    if (targetPiece === null) {
                        moves.push({row: targetR, col: targetC});
                    } else {
                        if (getPieceColor(targetPiece) === opponentColor) {
                            moves.push({row: targetR, col: targetC}); // Capture
                        }
                        break; // Blocked
                    }
                }
            };

            switch (pieceType) {
                case 'P': // Pawn
                    const direction = color === 'white' ? -1 : 1;
                    const startRow = color === 'white' ? 6 : 1;

                    // Forward 1
                    if (getPieceAt(r + direction, c) === null) {
                        addMove(r + direction, c);
                        // Forward 2 from start
                        if (r === startRow && getPieceAt(r + direction * 2, c) === null) {
                            addMove(r + direction * 2, c);
                        }
                    }
                    // Captures
                    [-1, 1].forEach(colOffset => {
                        const targetR = r + direction;
                        const targetC = c + colOffset;
                        if (isValidPos(targetR, targetC)) {
                            const targetPiece = getPieceAt(targetR, targetC);
                            if (targetPiece && getPieceColor(targetPiece) === opponentColor) {
                                moves.push({row: targetR, col: targetC});
                            }
                            // En passant
                            if (enPassantTarget && enPassantTarget.row === targetR && enPassantTarget.col === targetC) {
                                // For en passant, the target square is empty, but a pawn is captured 'behind' it.
                                moves.push({row: targetR, col: targetC, enPassant: true});
                            }
                        }
                    });
                    break;

                case 'R': // Rook
                    addSlidingMoves(1, 0); addSlidingMoves(-1, 0);
                    addSlidingMoves(0, 1); addSlidingMoves(0, -1);
                    break;

                case 'N': // Knight
                    [
                        {dr: -2, dc: -1}, {dr: -2, dc: 1}, {dr: -1, dc: -2}, {dr: -1, dc: 2},
                        {dr: 1, dc: -2}, {dr: 1, dc: 2}, {dr: 2, dc: -1}, {dr: 2, dc: 1}
                    ].forEach(d => addMove(r + d.dr, c + d.dc));
                    break;

                case 'B': // Bishop
                    addSlidingMoves(1, 1); addSlidingMoves(1, -1);
                    addSlidingMoves(-1, 1); addSlidingMoves(-1, -1);
                    break;

                case 'Q': // Queen
                    addSlidingMoves(1, 0); addSlidingMoves(-1, 0);
                    addSlidingMoves(0, 1); addSlidingMoves(0, -1);
                    addSlidingMoves(1, 1); addSlidingMoves(1, -1);
                    addSlidingMoves(-1, 1); addSlidingMoves(-1, -1);
                    break;

                case 'K': // King
                    for (let dr = -1; dr <= 1; dr++) {
                        for (let dc = -1; dc <= 1; dc++) {
                            if (dr === 0 && dc === 0) continue;
                            addMove(r + dr, c + dc);
                        }
                    }

                    // Castling
                    if (!castlingRights[color].kingMoved) {
                        const kingRow = color === 'white' ? 7 : 0;
                        // Kingside Castling (0-0)
                        if (!castlingRights[color].rookHRoved &&
                            getPieceAt(kingRow, 5) === null && getPieceAt(kingRow, 6) === null &&
                            getPieceAt(kingRow, 7) === (color === 'white' ? 'R' : 'r') &&
                            !isKingInCheck(kingRow, 4, color) && // King not in check
                            !wouldMovePutKingInCheck(kingRow, 4, kingRow, 5, color) && // Path clear of check
                            !wouldMovePutKingInCheck(kingRow, 4, kingRow, 6, color)) {
                            moves.push({row: kingRow, col: 6, castling: 'kingside'});
                        }
                        // Queenside Castling (0-0-0)
                        if (!castlingRights[color].rookARoved &&
                            getPieceAt(kingRow, 1) === null && getPieceAt(kingRow, 2) === null && getPieceAt(kingRow, 3) === null &&
                            getPieceAt(kingRow, 0) === (color === 'white' ? 'R' : 'r') &&
                            !isKingInCheck(kingRow, 4, color) && // King not in check
                            !wouldMovePutKingInCheck(kingRow, 4, kingRow, 3, color) && // Path clear of check
                            !wouldMovePutKingInCheck(kingRow, 4, kingRow, 2, color)) {
                            moves.push({row: kingRow, col: 2, castling: 'queenside'});
                        }
                    }
                    break;
            }
            return moves;
        }

        // Get all legal moves for a piece, considering checks
        function getLegalMoves(r, c) {
            const piece = board[r][c];
            if (!piece || getPieceColor(piece) !== currentPlayer) return [];

            const pseudoLegalMoves = getPseudoLegalMoves(r, c, piece);
            const legalMoves = pseudoLegalMoves.filter(move => {
                return !wouldMovePutKingInCheck(r, c, move.row, move.col, currentPlayer);
            });
            return legalMoves;
        }

        function getAllLegalMovesForPlayer(color) {
            const allMoves = [];
            for (let r = 0; r < 8; r++) {
                for (let c = 0; c < 8; c++) {
                    const piece = board[r][c];
                    if (piece && getPieceColor(piece) === color) {
                        const pieceMoves = getLegalMoves(r, c);
                        pieceMoves.forEach(move => allMoves.push(move));
                    }
                }
            }
            return allMoves;
        }

        function handleSquareClick(event) {
            if (gameOver) return;

            const targetSquare = event.currentTarget;
            const row = parseInt(targetSquare.dataset.row);
            const col = parseInt(targetSquare.dataset.col);
            const clickedPiece = board[row][col];

            // If a piece is selected
            if (selectedPiece) {
                // Check if clicking on the selected piece again to deselect
                if (selectedPiece.row === row && selectedPiece.col === col) {
                    deselectPiece();
                    return;
                }

                // Check if clicking on another piece of the same color to select it
                if (clickedPiece && getPieceColor(clickedPiece) === currentPlayer) {
                    selectPiece(row, col, clickedPiece);
                    return;
                }

                // Attempt to make a move
                const legalMoves = getLegalMoves(selectedPiece.row, selectedPiece.col);
                const targetMove = legalMoves.find(move => move.row === row && move.col === col);

                if (targetMove) {
                    makeMove(selectedPiece.row, selectedPiece.col, row, col, targetMove);
                    deselectPiece();
                } else {
                    gameStatusElement.textContent = "Invalid move!";
                    setTimeout(() => gameStatusElement.textContent = '', 2000);
                    deselectPiece(); // Deselect on invalid move attempt
                }
            } else {
                // No piece selected, try to select one
                if (clickedPiece && getPieceColor(clickedPiece) === currentPlayer) {
                    selectPiece(row, col, clickedPiece);
                }
            }
        }

        function selectPiece(row, col, piece) {
            deselectPiece(); // Clear any previous selection

            selectedPiece = {row, col, piece};
            document.querySelector(`.square[data-row="${row}"][data-col="${col}"]`).classList.add('selected');

            // Highlight valid moves
            const legalMoves = getLegalMoves(row, col);
            legalMoves.forEach(move => {
                const targetSquare = document.querySelector(`.square[data-row="${move.row}"][data-col="${move.col}"]`);
                if (targetSquare) {
                    targetSquare.classList.add('valid-move');
                    if (getPieceAt(move.row, move.col) || move.enPassant) { // Highlight captures including en passant
                         targetSquare.classList.add('possible-capture');
                    }
                }
            });
        }

        function deselectPiece() {
            if (selectedPiece) {
                document.querySelectorAll('.selected').forEach(el => el.classList.remove('selected'));
                document.querySelectorAll('.valid-move').forEach(el => el.classList.remove('valid-move'));
                document.querySelectorAll('.possible-capture').forEach(el => el.classList.remove('possible-capture'));
                selectedPiece = null;
            }
        }

        function makeMove(startR, startC, endR, endC, moveDetails) {
            const piece = board[startR][startC];
            const pieceType = piece.toUpperCase();
            const color = getPieceColor(piece);

            // Castling logic
            if (pieceType === 'K' && moveDetails.castling) {
                const kingRow = color === 'white' ? 7 : 0;
                if (moveDetails.castling === 'kingside') { // Kingside castling
                    board[kingRow][5] = board[kingRow][7]; // Move rook
                    board[kingRow][7] = null;
                } else if (moveDetails.castling === 'queenside') { // Queenside castling
                    board[kingRow][3] = board[kingRow][0]; // Move rook
                    board[kingRow][0] = null;
                }
                castlingRights[color].kingMoved = true;
                castlingRights[color].rookARoved = true; // Both rooks are considered moved for simplicity
                castlingRights[color].rookHRoved = true;
            } else { // Update castling rights for normal moves
                 if (pieceType === 'K') {
                    castlingRights[color].kingMoved = true;
                } else if (pieceType === 'R') {
                    if (startC === 0 && startR === (color === 'white' ? 7 : 0)) castlingRights[color].rookARoved = true;
                    if (startC === 7 && startR === (color === 'white' ? 7 : 0)) castlingRights[color].rookHRoved = true;
                }
            }


            // En passant logic
            let prevEnPassantTarget = enPassantTarget; // Save for check simulation
            enPassantTarget = null; // Clear target for next turn unless new pawn move creates one

            if (pieceType === 'P') {
                if (Math.abs(startR - endR) === 2) { // Pawn moved two squares, set en passant target
                    enPassantTarget = {row: (startR + endR) / 2, col: startC};
                }
                // Actual en passant capture
                if (moveDetails.enPassant) {
                     const pawnRow = color === 'white' ? endR + 1 : endR - 1;
                     board[pawnRow][endC] = null; // Remove the captured pawn
                }

                // Pawn promotion
                if ((color === 'white' && endR === 0) || (color === 'black' && endR === 7)) {
                    // For simplicity, auto-promote to Queen. A real game would have a choice.
                    board[startR][startC] = color === 'white' ? 'Q' : 'q';
                }
            }

            // Update king position
            if (pieceType === 'K') {
                if (color === 'white') whiteKingPos = {row: endR, col: endC};
                else blackKingPos = {row: endR, col: endC};
            }

            board[endR][endC] = board[startR][startC];
            board[startR][startC] = null;


            renderBoard(); // Update the UI immediately after the move

            // Switch turn
            currentPlayer = currentPlayer === 'white' ? 'black' : 'white';
            updateTurnIndicator();

            checkGameEndConditions();
        }

        function checkGameEndConditions() {
            const currentKingPos = currentPlayer === 'white' ? whiteKingPos : blackKingPos;
            const inCheck = isKingInCheck(currentKingPos.row, currentKingPos.col, currentPlayer);
            const legalMoves = getAllLegalMovesForPlayer(currentPlayer);

            if (inCheck && legalMoves.length === 0) {
                gameStatusElement.textContent = `Checkmate! ${currentPlayer === 'white' ? 'Black' : 'White'} wins!`;
                gameOver = true;
            } else if (!inCheck && legalMoves.length === 0) {
                gameStatusElement.textContent = `Stalemate! It's a draw!`;
                gameOver = true;
            } else if (inCheck) {
                gameStatusElement.textContent = `${currentPlayer === 'white' ? 'White' : 'Black'} is in Check!`;
            } else {
                gameStatusElement.textContent = '';
            }
        }


        // Event Listeners
        chessboardElement.addEventListener('click', (event) => {
            let target = event.target;
            // Ensure we get the .square element, even if piece <span> or text node is clicked
            while (target && !target.classList.contains('square')) {
                target = target.parentNode;
            }
            if (target && target.classList.contains('square')) {
                handleSquareClick({currentTarget: target});
            }
        });

        resetButton.addEventListener('click', initGame);

        // Initial setup
        initGame();

    </script>
</body>
</html>
ARTIFACT: chess_game.html