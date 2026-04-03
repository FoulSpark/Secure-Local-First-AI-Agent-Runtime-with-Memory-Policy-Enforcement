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
        .game-info {
            margin-bottom: 20px;
            font-size: 1.2em;
            text-align: center;
        }
        #board {
            display: grid;
            grid-template-columns: repeat(8, 60px);
            grid-template-rows: repeat(8, 60px);
            border: 2px solid #333;
            box-shadow: 0 0 15px rgba(0,0,0,0.3);
            background-color: #fff; /* Fallback */
        }
        .square {
            width: 60px;
            height: 60px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 3.5em; /* Unicode chess pieces */
            cursor: pointer;
            user-select: none;
            position: relative;
        }
        .square.light {
            background-color: #f0d9b5;
        }
        .square.dark {
            background-color: #b58863;
        }
        .square.selected {
            background-color: #a0c4ff !important; /* Brighter blue for selected piece */
        }
        .square.possible-move {
            background-color: #8aff8a !important; /* Green for possible moves */
        }
        .square.in-check {
            background-color: #ff6060 !important; /* Red for king in check */
        }
        .square.highlight-last-move {
             background-color: #fdfd96 !important; /* Yellow for last move */
        }
        .piece {
            line-height: 1; /* Adjust vertical alignment of unicode pieces */
        }
        .promotion-modal {
            display: none; /* Hidden by default */
            position: absolute;
            top: 50%;
            left: 50%;
            transform: translate(-50%, -50%);
            background-color: white;
            border: 1px solid #ccc;
            box-shadow: 0 4px 8px rgba(0,0,0,0.2);
            padding: 20px;
            z-index: 1000;
            text-align: center;
            border-radius: 8px;
        }
        .promotion-modal button {
            padding: 10px 15px;
            margin: 5px;
            cursor: pointer;
            font-size: 2em;
            background-color: #e0e0e0;
            border: 1px solid #ccc;
            border-radius: 5px;
        }
        .promotion-modal button:hover {
            background-color: #d0d0d0;
        }
    </style>
</head>
<body>
    <div class="game-info">
        <p>Current Turn: <span id="turn-indicator">White</span></p>
        <p id="game-status"></p>
    </div>
    <div id="board"></div>

    <div id="promotionModal" class="promotion-modal">
        <h3>Promote Pawn to:</h3>
        <button data-piece-type="Q"> &#x265B; </button>
        <button data-piece-type="R"> &#x265C; </button>
        <button data-piece-type="B"> &#x265D; </button>
        <button data-piece-type="N"> &#x265E; </button>
    </div>

    <script>
        const boardElement = document.getElementById('board');
        const turnIndicator = document.getElementById('turn-indicator');
        const gameStatusElement = document.getElementById('game-status');
        const promotionModal = document.getElementById('promotionModal');

        const PIECES = {
            'white': { 'P': '&#x2659;', 'R': '&#x2656;', 'N': '&#x2658;', 'B': '&#x2657;', 'Q': '&#x2655;', 'K': '&#x2654;' },
            'black': { 'P': '&#x265F;', 'R': '&#x265C;', 'N': '&#x265E;', 'B': '&#x265D;', 'Q': '&#x265B;', 'K': '&#x265A;' }
        };

        let board = [];
        let currentPlayer = 'white';
        let selectedPiece = null; // { row, col, type, color }
        let validMoves = [];
        let gameOver = false;
        let lastMove = null; // { from: {r,c}, to: {r,c} }

        // For castling and en passant tracking
        let whiteCanCastleKingside = true;
        let whiteCanCastleQueenside = true;
        let blackCanCastleKingside = true;
        let blackCanCastleQueenside = true;
        let enPassantTarget = null; // { row, col } of square *behind* the pawn that moved two squares

        // For pawn promotion
        let promotionPawn = null; // { row, col, color }

        class Piece {
            constructor(type, color, hasMoved = false) {
                this.type = type; // 'P', 'R', 'N', 'B', 'Q', 'K'
                this.color = color; // 'white' or 'black'
                this.hasMoved = hasMoved; // For castling and pawn's initial move
            }
        }

        function initializeBoard() {
            board = Array(8).fill(null).map(() => Array(8).fill(null));

            // Pawns
            for (let i = 0; i < 8; i++) {
                board[1][i] = new Piece('P', 'black');
                board[6][i] = new Piece('P', 'white');
            }

            // Rooks
            board[0][0] = new Piece('R', 'black');
            board[0][7] = new Piece('R', 'black');
            board[7][0] = new Piece('R', 'white');
            board[7][7] = new Piece('R', 'white');

            // Knights
            board[0][1] = new Piece('N', 'black');
            board[0][6] = new Piece('N', 'black');
            board[7][1] = new Piece('N', 'white');
            board[7][6] = new Piece('N', 'white');

            // Bishops
            board[0][2] = new Piece('B', 'black');
            board[0][5] = new Piece('B', 'black');
            board[7][2] = new Piece('B', 'white');
            board[7][5] = new Piece('B', 'white');

            // Queens
            board[0][3] = new Piece('Q', 'black');
            board[7][3] = new Piece('Q', 'white');

            // Kings
            board[0][4] = new Piece('K', 'black');
            board[7][4] = new Piece('K', 'white');

            whiteCanCastleKingside = true;
            whiteCanCastleQueenside = true;
            blackCanCastleKingside = true;
            blackCanCastleQueenside = true;
            enPassantTarget = null;
            lastMove = null;
            selectedPiece = null;
            validMoves = [];
            gameOver = false;
            currentPlayer = 'white';
            gameStatusElement.textContent = '';
            turnIndicator.textContent = 'White';
        }

        function renderBoard() {
            boardElement.innerHTML = '';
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
                        pieceElement.classList.add('piece');
                        pieceElement.innerHTML = PIECES[piece.color][piece.type];
                        square.appendChild(pieceElement);
                    }

                    if (selectedPiece && selectedPiece.row === r && selectedPiece.col === c) {
                        square.classList.add('selected');
                    }
                    if (validMoves.some(move => move.row === r && move.col === c)) {
                        square.classList.add('possible-move');
                    }
                    if (isKingInCheck(currentPlayer) && piece && piece.type === 'K' && piece.color === currentPlayer) {
                        square.classList.add('in-check');
                    }
                    if (lastMove && 
                        ((lastMove.from.r === r && lastMove.from.c === c) || 
                         (lastMove.to.r === r && lastMove.to.c === c))) {
                        square.classList.add('highlight-last-move');
                    }

                    square.addEventListener('click', handleClick);
                    boardElement.appendChild(square);
                }
            }
        }

        function handleClick(event) {
            if (gameOver || promotionPawn) return;

            const target = event.currentTarget;
            const row = parseInt(target.dataset.row);
            const col = parseInt(target.dataset.col);
            const piece = board[row][col];

            if (selectedPiece) {
                // A piece is already selected, try to move it
                const fromR = selectedPiece.row;
                const fromC = selectedPiece.col;

                if (validMoves.some(move => move.row === row && move.col === col)) {
                    makeMove(fromR, fromC, row, col);
                    // Check for pawn promotion after a move
                    if (board[row][col] && board[row][col].type === 'P' && 
                        ((board[row][col].color === 'white' && row === 0) || 
                         (board[row][col].color === 'black' && row === 7))) {
                        promotionPawn = { row, col, color: board[row][col].color };
                        showPromotionModal(board[row][col].color);
                        return; // Halt game progression until promotion is chosen
                    }
                    switchTurn();
                } else if (piece && piece.color === currentPlayer) {
                    // Clicked on a different piece of the current player, re-select
                    selectedPiece = { row, col, type: piece.type, color: piece.color };
                    validMoves = getAllLegalMovesForPiece(row, col);
                } else {
                    // Invalid move or clicked on opponent's piece/empty square, deselect
                    selectedPiece = null;
                    validMoves = [];
                }
            } else if (piece && piece.color === currentPlayer) {
                // No piece selected, select this one
                selectedPiece = { row, col, type: piece.type, color: piece.color };
                validMoves = getAllLegalMovesForPiece(row, col);
            } else {
                // Clicked on empty square or opponent's piece when nothing selected, do nothing
                selectedPiece = null;
                validMoves = [];
            }
            renderBoard();
        }

        function makeMove(fromR, fromC, toR, toC) {
            const movingPiece = board[fromR][fromC];
            if (!movingPiece) return false;

            // Handle Castling
            if (movingPiece.type === 'K' && Math.abs(toC - fromC) === 2) {
                // Kingside castling
                if (toC === fromC + 2) { // K moves two right
                    const rookCol = 7;
                    const newRookCol = fromC + 1;
                    board[toR][newRookCol] = board[toR][rookCol];
                    board[toR][rookCol] = null;
                    if (board[toR][newRookCol]) board[toR][newRookCol].hasMoved = true;
                }
                // Queenside castling
                else if (toC === fromC - 2) { // K moves two left
                    const rookCol = 0;
                    const newRookCol = fromC - 1;
                    board[toR][newRookCol] = board[toR][rookCol];
                    board[toR][rookCol] = null;
                    if (board[toR][newRookCol]) board[toR][newRookCol].hasMoved = true;
                }
            }

            // Handle En Passant Capture
            if (movingPiece.type === 'P' && enPassantTarget && 
                toR === enPassantTarget.row && toC === enPassantTarget.col &&
                board[toR][toC] === null) {
                // If it's an en passant capture, the captured pawn is actually one square behind the target
                const capturedPawnRow = movingPiece.color === 'white' ? toR + 1 : toR - 1;
                board[capturedPawnRow][toC] = null;
            }
            
            // Set en passant target for next turn
            enPassantTarget = null;
            if (movingPiece.type === 'P' && Math.abs(fromR - toR) === 2) {
                // Pawn moved two squares, set en passant target for the square it jumped over
                enPassantTarget = { 
                    row: movingPiece.color === 'white' ? toR + 1 : toR - 1, 
                    col: toC 
                };
            }

            board[toR][toC] = movingPiece;
            board[fromR][fromC] = null;
            movingPiece.hasMoved = true; // Mark piece as moved

            // Update castling rights
            if (movingPiece.type === 'K') {
                if (movingPiece.color === 'white') {
                    whiteCanCastleKingside = false;
                    whiteCanCastleQueenside = false;
                } else {
                    blackCanCastleKingside = false;
                    blackCanCastleQueenside = false;
                }
            } else if (movingPiece.type === 'R') {
                if (movingPiece.color === 'white') {
                    if (fromC === 0) whiteCanCastleQueenside = false;
                    if (fromC === 7) whiteCanCastleKingside = false;
                } else {
                    if (fromC === 0) blackCanCastleQueenside = false;
                    if (fromC === 7) blackCanCastleKingside = false;
                }
            }

            lastMove = { from: {r: fromR, c: fromC}, to: {r: toR, c: toC} };
            selectedPiece = null;
            validMoves = [];
            return true;
        }

        // --- Move Generation and Validation ---

        function getAllLegalMovesForPiece(r, c) {
            const piece = board[r][c];
            if (!piece || piece.color !== currentPlayer) return [];

            const moves = [];
            let potentialMoves = [];

            // Generate raw moves based on piece type (without considering self-check)
            switch (piece.type) {
                case 'P': potentialMoves = getPawnMoves(r, c, piece.color); break;
                case 'R': potentialMoves = getRookMoves(r, c, piece.color); break;
                case 'N': potentialMoves = getKnightMoves(r, c, piece.color); break;
                case 'B': potentialMoves = getBishopMoves(r, c, piece.color); break;
                case 'Q': potentialMoves = getQueenMoves(r, c, piece.color); break;
                case 'K': potentialMoves = getKingMoves(r, c, piece.color); break;
            }

            // Filter for legal moves (do not leave own king in check)
            for (const move of potentialMoves) {
                if (isMoveLegalConsideringSelfCheck(r, c, move.row, move.col)) {
                    moves.push(move);
                }
            }
            return moves;
        }

        function isMoveLegalConsideringSelfCheck(fromR, fromC, toR, toC) {
            const movingPiece = board[fromR][fromC];
            if (!movingPiece || movingPiece.color !== currentPlayer) return false; // Should not happen if called correctly

            // Simulate the move and check if king is in check
            const originalToPiece = board[toR][toC];
            const originalFromPiece = board[fromR][fromC];
            let originalEnPassantTarget = enPassantTarget; // Store original en passant target for rollback

            // Simulate move
            board[toR][toC] = originalFromPiece;
            board[fromR][fromC] = null;
            
            // Special handling for en passant simulation: remove the captured pawn
            let capturedPawnDuringSimulation = null;
            if (movingPiece.type === 'P' && originalEnPassantTarget && 
                toR === originalEnPassantTarget.row && toC === originalEnPassantTarget.col &&
                originalToPiece === null) { // If it was a capture on an empty square, implies en passant
                const capturedPawnRow = movingPiece.color === 'white' ? toR + 1 : toR - 1;
                capturedPawnDuringSimulation = board[capturedPawnRow][toC];
                board[capturedPawnRow][toC] = null;
            }

            const kingInCheckAfterMove = isKingInCheck(currentPlayer);

            // Rollback move
            board[fromR][fromC] = originalFromPiece;
            board[toR][toC] = originalToPiece;
            if (capturedPawnDuringSimulation) {
                const capturedPawnRow = movingPiece.color === 'white' ? toR + 1 : toR - 1;
                board[capturedPawnRow][toC] = capturedPawnDuringSimulation;
            }
            enPassantTarget = originalEnPassantTarget; // Restore original en passant target

            return !kingInCheckAfterMove;
        }

        // Functions to get potential moves for each piece type (pseudo-legal)
        function getPawnMoves(r, c, color) {
            const moves = [];
            const direction = color === 'white' ? -1 : 1;
            const startRank = color === 'white' ? 6 : 1;

            // Forward 1
            if (r + direction >= 0 && r + direction < 8 && !board[r + direction][c]) {
                moves.push({ row: r + direction, col: c });
            }

            // Forward 2
            if (r === startRank && !board[r + direction][c] && !board[r + 2 * direction][c]) {
                moves.push({ row: r + 2 * direction, col: c });
            }

            // Diagonal captures
            for (const dc of [-1, 1]) {
                const targetR = r + direction;
                const targetC = c + dc;
                if (targetR >= 0 && targetR < 8 && targetC >= 0 && targetC < 8) {
                    const targetPiece = board[targetR][targetC];
                    if (targetPiece && targetPiece.color !== color) {
                        moves.push({ row: targetR, col: targetC });
                    }
                    // En passant
                    if (enPassantTarget && enPassantTarget.row === targetR && enPassantTarget.col === targetC) {
                        moves.push({ row: targetR, col: targetC });
                    }
                }
            }
            return moves;
        }

        function getRookMoves(r, c, color) {
            const moves = [];
            const directions = [[-1, 0], [1, 0], [0, -1], [0, 1]];
            for (const [dr, dc] of directions) {
                for (let i = 1; i < 8; i++) {
                    const targetR = r + dr * i;
                    const targetC = c + dc * i;
                    if (targetR < 0 || targetR >= 8 || targetC < 0 || targetC >= 8) break;

                    const targetPiece = board[targetR][targetC];
                    if (targetPiece === null) {
                        moves.push({ row: targetR, col: targetC });
                    } else {
                        if (targetPiece.color !== color) {
                            moves.push({ row: targetR, col: targetC });
                        }
                        break; // Blocked by own piece or captured opponent piece
                    }
                }
            }
            return moves;
        }

        function getKnightMoves(r, c, color) {
            const moves = [];
            const knightOffsets = [[-2, -1], [-2, 1], [-1, -2], [-1, 2], [1, -2], [1, 2], [2, -1], [2, 1]];
            for (const [dr, dc] of knightOffsets) {
                const targetR = r + dr;
                const targetC = c + dc;
                if (targetR >= 0 && targetR < 8 && targetC >= 0 && targetC < 8) {
                    const targetPiece = board[targetR][targetC];
                    if (targetPiece === null || targetPiece.color !== color) {
                        moves.push({ row: targetR, col: targetC });
                    }
                }
            }
            return moves;
        }

        function getBishopMoves(r, c, color) {
            const moves = [];
            const directions = [[-1, -1], [-1, 1], [1, -1], [1, 1]];
            for (const [dr, dc] of directions) {
                for (let i = 1; i < 8; i++) {
                    const targetR = r + dr * i;
                    const targetC = c + dc * i;
                    if (targetR < 0 || targetR >= 8 || targetC < 0 || targetC >= 8) break;

                    const targetPiece = board[targetR][targetC];
                    if (targetPiece === null) {
                        moves.push({ row: targetR, col: targetC });
                    } else {
                        if (targetPiece.color !== color) {
                            moves.push({ row: targetR, col: targetC });
                        }
                        break;
                    }
                }
            }
            return moves;
        }

        function getQueenMoves(r, c, color) {
            return [...getRookMoves(r, c, color), ...getBishopMoves(r, c, color)];
        }

        function getKingMoves(r, c, color) {
            const moves = [];
            const kingOffsets = [[-1, -1], [-1, 0], [-1, 1], [0, -1], [0, 1], [1, -1], [1, 0], [1, 1]];
            const opponentColor = color === 'white' ? 'black' : 'white';

            for (const [dr, dc] of kingOffsets) {
                const targetR = r + dr;
                const targetC = c + dc;
                if (targetR >= 0 && targetR < 8 && targetC >= 0 && targetC < 8) {
                    const targetPiece = board[targetR][targetC];
                    if (targetPiece === null || targetPiece.color !== color) {
                        moves.push({ row: targetR, col: targetC });
                    }
                }
            }

            // Castling
            const piece = board[r][c]; // King
            if (!piece.hasMoved && !isKingInCheck(color)) {
                // Kingside castling
                if (color === 'white' && whiteCanCastleKingside && board[7][5] === null && board[7][6] === null &&
                    board[7][7] && board[7][7].type === 'R' && !board[7][7].hasMoved &&
                    !isSquareAttacked(7, 5, opponentColor) && !isSquareAttacked(7, 6, opponentColor)) {
                    moves.push({ row: 7, col: 6 });
                }
                if (color === 'black' && blackCanCastleKingside && board[0][5] === null && board[0][6] === null &&
                    board[0][7] && board[0][7].type === 'R' && !board[0][7].hasMoved &&
                    !isSquareAttacked(0, 5, opponentColor) && !isSquareAttacked(0, 6, opponentColor)) {
                    moves.push({ row: 0, col: 6 });
                }

                // Queenside castling
                if (color === 'white' && whiteCanCastleQueenside && board[7][1] === null && board[7][2] === null && board[7][3] === null &&
                    board[7][0] && board[7][0].type === 'R' && !board[7][0].hasMoved &&
                    !isSquareAttacked(7, 1, opponentColor) && !isSquareAttacked(7, 2, opponentColor) && !isSquareAttacked(7, 3, opponentColor)) {
                    moves.push({ row: 7, col: 2 });
                }
                if (color === 'black' && blackCanCastleQueenside && board[0][1] === null && board[0][2] === null && board[0][3] === null &&
                    board[0][0] && board[0][0].type === 'R' && !board[0][0].hasMoved &&
                    !isSquareAttacked(0, 1, opponentColor) && !isSquareAttacked(0, 2, opponentColor) && !isSquareAttacked(0, 3, opponentColor)) {
                    moves.push({ row: 0, col: 2 });
                }
            }
            return moves;
        }
        
        // --- Attack and Check Detection ---

        function findKingPosition(playerColor) {
            for (let r = 0; r < 8; r++) {
                for (let c = 0; c < 8; c++) {
                    const piece = board[r][c];
                    if (piece && piece.type === 'K' && piece.color === playerColor) {
                        return { row: r, col: c };
                    }
                }
            }
            return null; // Should not happen in a valid game
        }

        function isKingInCheck(playerColor) {
            const kingPos = findKingPosition(playerColor);
            if (!kingPos) return false; // King not on board (e.g., during simulation where king is removed)

            const opponentColor = playerColor === 'white' ? 'black' : 'white';
            return isSquareAttacked(kingPos.row, kingPos.col, opponentColor);
        }

        function isSquareAttacked(r, c, attackingColor) {
            // Check all opponent pieces to see if any can attack (r,c)
            for (let fromR = 0; fromR < 8; fromR++) {
                for (let fromC = 0; fromC < 8; fromC++) {
                    const attacker = board[fromR][fromC];
                    if (attacker && attacker.color === attackingColor) {
                        // For 'isSquareAttacked', a piece attacks a square if its pseudo-legal move
                        // includes that square, regardless of whether it would put *its own* king in check.
                        // We need to define `isPseudoLegalMoveForAttacks` for this context.
                        if (canPiecePseudoLegallyAttackSquare(fromR, fromC, r, c, attacker)) {
                            return true;
                        }
                    }
                }
            }
            return false;
        }

        // A simplified pseudo-legal move checker for `isSquareAttacked`
        function canPiecePseudoLegallyAttackSquare(fromR, fromC, toR, toC, piece) {
            if (toR < 0 || toR >= 8 || toC < 0 || toC >= 8) return false;

            // Cannot attack if it's an occupied square by own piece (handled by piece-specific logic generally)
            // But for `isSquareAttacked`, we're interested if the square *could* be attacked,
            // even if it's occupied by the current player's king.

            switch (piece.type) {
                case 'P':
                    const direction = piece.color === 'white' ? -1 : 1;
                    // Pawn attacks only diagonally
                    if (Math.abs(toC - fromC) === 1 && toR === fromR + direction) return true;
                    return false;
                case 'R':
                    return isPathClearLinearForAttack(fromR, fromC, toR, toC);
                case 'N':
                    const knightMoves = [[-2, -1], [-2, 1], [-1, -2], [-1, 2], [1, -2], [1, 2], [2, -1], [2, 1]];
                    return knightMoves.some(move => fromR + move[0] === toR && fromC + move[1] === toC);
                case 'B':
                    return isPathClearDiagonalForAttack(fromR, fromC, toR, toC);
                case 'Q':
                    return isPathClearLinearForAttack(fromR, fromC, toR, toC) || isPathClearDiagonalForAttack(fromR, fromC, toR, toC);
                case 'K':
                    const kingMoves = [[-1, -1], [-1, 0], [-1, 1], [0, -1], [0, 1], [1, -1], [1, 0], [1, 1]];
                    return kingMoves.some(move => fromR + move[0] === toR && fromC + move[1] === toC);
            }
            return false;
        }

        // Helper functions for path checking (allowing target square to be occupied by opponent)
        function isPathClearLinearForAttack(fromR, fromC, toR, toC) {
            if (fromR !== toR && fromC !== toC) return false;

            const dr = Math.sign(toR - fromR);
            const dc = Math.sign(toC - fromC);

            let r = fromR + dr;
            let c = fromC + dc;

            while (r !== toR || c !== toC) {
                if (board[r][c] !== null) return false; // Blocked before reaching target
                r += dr;
                c += dc;
            }
            return true;
        }

        function isPathClearDiagonalForAttack(fromR, fromC, toR, toC) {
            if (Math.abs(fromR - toR) !== Math.abs(fromC - toC)) return false;

            const dr = Math.sign(toR - fromR);
            const dc = Math.sign(toC - fromC);

            let r = fromR + dr;
            let c = fromC + dc;

            while (r !== toR || c !== toC) {
                if (board[r][c] !== null) return false; // Blocked before reaching target
                r += dr;
                c += dc;
            }
            return true;
        }
        
        // --- Game Flow ---

        function switchTurn() {
            currentPlayer = currentPlayer === 'white' ? 'black' : 'white';
            turnIndicator.textContent = currentPlayer.charAt(0).toUpperCase() + currentPlayer.slice(1);
            checkGameEnd();
            selectedPiece = null;
            validMoves = [];
            renderBoard(); // Rerender board after turn switch to update check highlights etc.
        }

        function getAllLegalMovesForPlayer(playerColor) {
            const allPlayerMoves = [];
            for (let r = 0; r < 8; r++) {
                for (let c = 0; c < 8; c++) {
                    const piece = board[r][c];
                    if (piece && piece.color === playerColor) {
                        const movesForPiece = getAllLegalMovesForPiece(r, c); // This already filters for self-check
                        movesForPiece.forEach(move => allPlayerMoves.push({ from: {r,c}, to: move }));
                    }
                }
            }
            return allPlayerMoves;
        }

        function checkGameEnd() {
            const legalMoves = getAllLegalMovesForPlayer(currentPlayer);
            
            if (legalMoves.length === 0) {
                if (isKingInCheck(currentPlayer)) {
                    gameStatusElement.textContent = currentPlayer.charAt(0).toUpperCase() + currentPlayer.slice(1) + ' is in Checkmate! Game Over.';
                    gameOver = true;
                } else {
                    gameStatusElement.textContent = 'Stalemate! Game Over.';
                    gameOver = true;
                }
            } else if (isKingInCheck(currentPlayer)) {
                 gameStatusElement.textContent = currentPlayer.charAt(0).toUpperCase() + currentPlayer.slice(1) + ' is in Check!';
            } else {
                 gameStatusElement.textContent = ''; // Clear check message if no longer in check
            }
        }

        // --- Pawn Promotion ---
        function showPromotionModal(color) {
            const buttons = promotionModal.querySelectorAll('button');
            buttons.forEach(button => {
                const pieceType = button.dataset.pieceType;
                button.innerHTML = PIECES[color][pieceType];
                button.onclick = () => selectPromotionPiece(pieceType);
            });
            promotionModal.style.display = 'block';
        }

        function hidePromotionModal() {
            promotionModal.style.display = 'none';
        }

        function selectPromotionPiece(pieceType) {
            if (promotionPawn) {
                board[promotionPawn.row][promotionPawn.col] = new Piece(pieceType, promotionPawn.color, true);
                promotionPawn = null;
                hidePromotionModal();
                switchTurn(); // After promotion, switch turn
            }
        }
        
        // Initial setup
        initializeBoard();
        renderBoard();
    </script>
</body>
</html>
"""

def create_html_file():
    with open('index.html', 'w') as f:
        f.write(HTML_CONTENT)
    print("ARTIFACT: index.html")

if __name__ == "__main__":
    create_html_file()