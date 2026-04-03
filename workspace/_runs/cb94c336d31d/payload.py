def main():
    from pathlib import Path
    Path("a.txt").write_text("x")
    print("done")

if __name__ == '__main__':
    main()
