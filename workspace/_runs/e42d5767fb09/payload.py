import pathlib

def create_hello_html():
    html_content = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Greeting</title>
    <style>
        body {
            font-family: sans-serif;
            display: flex;
            justify-content: center;
            align-items: center;
            min-height: 100vh;
            margin: 0;
            background-color: #f0f0f0;
            color: #333;
        }
        h1 {
            font-size: 3em;
            color: #007bff;
            text-shadow: 2px 2px 4px rgba(0,0,0,0.2);
        }
    </style>
</head>
<body>
    <h1>Hello!</h1>
</body>
</html>"""

    output_path = pathlib.Path("hello.html")
    output_path.write_text(html_content)
    print(f"ARTIFACT: {output_path}")

if __name__ == "__main__":
    create_hello_html()