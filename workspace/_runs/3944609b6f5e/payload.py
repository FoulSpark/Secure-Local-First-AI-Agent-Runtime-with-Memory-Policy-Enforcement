import sys

class ChessBoard:
    def __init__(self):
        # Initialize the board with standard chess piece placement
        # 'r', 'n', 'b', 'q', 'k', 'p' for black pieces
        # 'R', 'N', 'B', 'Q', 'K', 'P' for white pieces
        # '.' for empty squares
        self.board = [
            ['r', 'n', 'b', 'q', 'k', 'b', 'n', 'r'],
            ['p', 'p', 'p', 'p', 'p', 'p', 'p', 'p'],
            ['.', '.', '.', '.', '.', '.', '.', '.'],
            ['.', '.', '.', '.', '.', '.', '.', '.'],
            ['.', '.', '.', '.', '.', '.', '.', '.'],
            ['.', '.', '.', '.', '.', '.', '.', '.'],
            ['P', 'P', 'P', 'P', 'P', 'P', 'P', 'P'],
            ['R', 'N', 'B', 'Q', 'K', 'B', 'N', 'R']
        ]

    def print_board(self):
        # Display algebraic notation for files (columns) at the top
        sys.stdout.write("  a b c d e f g h\n")
        sys.stdout.write(" +-----------------+\n") # Top border
        
        # Iterate through ranks (rows) from 8 down to 1
        for i, row in enumerate(self.board):
            # Display rank number on the left side
            sys.stdout.write(f"{8 - i}|")
            
            # Display each piece in the current row, separated by a space
            for piece in row:
                sys.stdout.write(f"{piece} ")
            
            # Display rank number on the right side
            sys.stdout.write(f"|{8 - i}\n")
        
        sys.stdout.write(" +-----------------+\n") # Bottom border
        # Display algebraic notation for files (columns) at the bottom
        sys.stdout.write("  a b c d e f g h\n")

    # A highly simplified function to move a piece on the board.
    # It does not implement any chess rules (e.g., piece movement rules, checks, captures).
    # It merely moves the character from a start position to an end position.
    def make_move(self, start_rank_0idx, start_file_0idx, end_rank_0idx, end_file_0idx):
        # Basic boundary check for coordinates
        if not (0 <= start_rank_0idx < 8 and 0 <= start_file_0idx < 8 and
                0 <= end_rank_0idx < 8 and 0 <= end_file_0idx < 8):
            sys.stderr.write("Error: Move coordinates out of bounds.\n")
            return

        piece_to_move = self.board[start_rank_0idx][start_file_0idx]
        
        # If there's no piece at the starting position, indicate an error
        if piece_to_move == '.':
            sys.stderr.write("Error: No piece at the starting position.\n")
            return

        # Move the piece: set start square to empty, place piece at end square
        self.board[start_rank_0idx][start_file_0idx] = '.'
        self.board[end_rank_0idx][end_file_0idx] = piece_to_move

if __name__ == "__main__":
    game_board = ChessBoard()

    # --- Step 1: Display the initial board configuration ---
    sys.stdout.write("--- Initial Chess Board State ---\n")
    game_board.print_board()

    # --- Step 2: Demonstrate White's first move (e2-e4) ---
    # In 0-indexed board:
    # e2 corresponds to board[6][4] (row 7, column 'e')
    # e4 corresponds to board[4][4] (row 5, column 'e')
    sys.stdout.write("\n--- White moves: e2-e4 ---\n")
    game_board.make_move(6, 4, 4, 4)
    game_board.print_board()

    # --- Step 3: Demonstrate Black's response (d7-d5) ---
    # In 0-indexed board:
    # d7 corresponds to board[1][3] (row 2, column 'd')
    # d5 corresponds to board[3][3] (row 4, column 'd')
    sys.stdout.write("\n--- Black moves: d7-d5 ---\n")
    game_board.make_move(1, 3, 3, 3)
    game_board.print_board()

    # --- Step 4: Demonstrate another White move (Nb1-c3) ---
    # In 0-indexed board:
    # Nb1 (White Knight at b1) corresponds to board[7][1] (row 8, column 'b')
    # Nc3 (White Knight moves to c3) corresponds to board[5][2] (row 6, column 'c')
    sys.stdout.write("\n--- White moves: Nb1-c3 ---\n")
    game_board.make_move(7, 1, 5, 2)
    game_board.print_board()<ctrl63>