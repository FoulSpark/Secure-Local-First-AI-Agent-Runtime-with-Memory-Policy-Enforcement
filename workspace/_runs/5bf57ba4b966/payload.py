def main():
    from pathlib import Path
    Path('c.txt').write_text('z')
    print('done')

if __name__ == '__main__':
    main()
