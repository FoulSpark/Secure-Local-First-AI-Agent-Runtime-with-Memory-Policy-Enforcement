import pathlib
import os
import json

# --- Configuration for the platform ---
# Define the port here for use in the generating script and to embed in app.py
SERVER_PORT = 8000

# Video metadata for placeholder videos
VIDEO_METADATA = [
    {"id": 1, "title": "Exploring the Cosmos", "file": "video1.mp4", "thumbnail": "thumbnail1.jpg", "description": "A breathtaking journey through distant galaxies, discovering nebulae, black holes, and new star systems far beyond our solar neighborhood."},
    {"id": 2, "title": "Ocean Depths Unveiled", "file": "video2.mp4", "thumbnail": "thumbnail2.jpg", "description": "Dive deep into the mysterious world hidden beneath the waves, encountering fascinating marine life and exploring vibrant coral reefs."},
    {"id": 3, "title": "Mountain Peaks Adventure", "file": "video3.mp4", "thumbnail": "thumbnail3.jpg", "description": "Experience the thrill of scaling majestic mountains, with breathtaking views from the top and insights into high-altitude ecosystems."},
]

# Define base paths using pathlib.Path
WORKSPACE_ROOT = pathlib.Path(".")
ASSETS_DIR = WORKSPACE_ROOT / "assets"
VIDEOS_DIR = ASSETS_DIR / "videos"
THUMBNAILS_DIR = ASSETS_DIR / "thumbnails"

# Ensure directories exist
for d in [ASSETS_DIR, VIDEOS_DIR, THUMBNAILS_DIR]:
    d.mkdir(parents=True, exist_ok=True)

# --- Content for app.py ---
APP_PY_CONTENT = f"""
import http.server
import socketserver
import os
import pathlib
import urllib.parse
import json

PORT = {SERVER_PORT}
DIRECTORY = "." # The directory to serve files from

# Video metadata, must match files created by the generator script
VIDEO_METADATA = {json.dumps(VIDEO_METADATA, indent=4)}

class MyHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        # Allow serving from the current directory (where app.py is located)
        super().__init__(*args, directory=DIRECTORY, **kwargs)

    def do_GET(self):
        parsed_path = urllib.parse.urlparse(self.path)
        path = parsed_path.path

        if path == '/':
            self.send_file('index.html', 'text/html; charset=utf-8')
        elif path.startswith('/video/'):
            try:
                video_id_str = path.split('/video/')[-1]
                video_id = int(video_id_str)
                self.serve_video_page(video_id)
            except ValueError:
                self.send_error(404, "Invalid video ID")
        elif path == '/style.css':
            self.send_file('style.css', 'text/css; charset=utf-8')
        elif path.startswith('/assets/videos/') and path.endswith('.mp4'):
            # Convert /assets/videos/video1.mp4 to assets/videos/video1.mp4 for local file access
            self.send_file(pathlib.Path(path).relative_to('/').as_posix(), 'video/mp4')
        elif path.startswith('/assets/thumbnails/') and (path.endswith('.jpg') or path.endswith('.png')):
            self.send_file(pathlib.Path(path).relative_to('/').as_posix(), 'image/jpeg')
        else:
            # If none of the specific application paths match, return a 404
            self.send_error(404, "Not Found")

    def send_file(self, file_path_relative_to_root, content_type):
        full_path = pathlib.Path(DIRECTORY) / file_path_relative_to_root
        if not full_path.is_file():
            self.send_error(404, "File not found")
            return

        try:
            self.send_response(200)
            self.send_header('Content-type', content_type)
            self.send_header('Content-Length', str(os.path.getsize(full_path)))
            self.end_headers()
            with open(full_path, 'rb') as f:
                self.wfile.write(f.read())
        except Exception as e:
            self.send_error(500, f"Error serving file: {{e}}")

    def serve_video_page(self, video_id):
        video_data = next((v for v in VIDEO_METADATA if v['id'] == video_id), None)
        if not video_data:
            self.send_error(404, "Video not found")
            return

        template_path = pathlib.Path(DIRECTORY) / 'video_template.html'
        if not template_path.is_file():
            self.send_error(500, "Video template not found")
            return

        try:
            with open(template_path, 'r', encoding='utf-8') as f:
                template_content = f.read()

            rendered_html = template_content.replace('{{ video.title }}', video_data['title'])
            rendered_html = rendered_html.replace('{{ video.src }}', f'/assets/videos/{{video_data["file"]}}')
            rendered_html = rendered_html.replace('{{ video.description }}', video_data['description'])


            self.send_response(200)
            self.send_header('Content-type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(rendered_html.encode('utf-8'))
        except Exception as e:
            self.send_error(500, f"Error rendering video page: {{e}}")

if __name__ == '__main__':
    with socketserver.TCPServer(("", PORT), MyHandler) as httpd:
        print(f"Serving at http://localhost:{{PORT}}")
        print("Press Ctrl+C to stop.")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\\nServer stopped.")
            httpd.shutdown()
"""

# --- Content for index.html ---
INDEX_HTML_CONTENT = f"""
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>StreamHub - Home</title>
    <link rel="stylesheet" href="/style.css">
</head>
<body>
    <header class="main-header">
        <div class="container">
            <h1><a href="/">StreamHub</a></h1>
            <nav>
                <a href="/">Home</a>
            </nav>
        </div>
    </header>
    <main class="container">
        <h2 class="section-title">Latest Videos</h2>
        <div class="video-grid">
"""
for video in VIDEO_METADATA:
    INDEX_HTML_CONTENT += f"""
            <a href="/video/{video['id']}" class="video-card">
                <img src="/assets/thumbnails/{video['thumbnail']}" alt="{video['title']}" class="video-thumbnail">
                <div class="video-card-content">
                    <h3 class="video-title">{video['title']}</h3>
                    <p class="video-description">{video['description']}</p>
                </div>
            </a>
"""
INDEX_HTML_CONTENT += f"""
        </div>
    </main>
    <footer class="main-footer">
        <div class="container">
            <p>&copy; 2023 StreamHub. All rights reserved.</p>
        </div>
    </footer>
</body>
</html>
"""

# --- Content for video_template.html ---
VIDEO_TEMPLATE_HTML_CONTENT = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>StreamHub - {{ video.title }}</title>
    <link rel="stylesheet" href="/style.css">
</head>
<body>
    <header class="main-header">
        <div class="container">
            <h1><a href="/">StreamHub</a></h1>
            <nav>
                <a href="/">Home</a>
            </nav>
        </div>
    </header>
    <main class="container video-player-page">
        <h2 class="video-page-title">{{ video.title }}</h2>
        <div class="video-container">
            <video controls preload="auto" class="main-video">
                <source src="{{ video.src }}" type="video/mp4">
                Your browser does not support the video tag.
            </video>
        </div>
        <p class="video-page-description">{{ video.description }}</p>
    </main>
    <footer class="main-footer">
        <div class="container">
            <p>&copy; 2023 StreamHub. All rights reserved.</p>
        </div>
    </footer>
</body>
</html>
"""

# --- Content for style.css ---
STYLE_CSS_CONTENT = """
:root {
    --primary-color: #e50914; /* Netflix Red */
    --secondary-color: #b8070e;
    --background-color: #141414; /* Dark background */
    --text-color: #e0e0e0;
    --card-background: #222;
    --border-color: #333;
    --font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif;
}

/* Base Styles */
body {
    font-family: var(--font-family);
    margin: 0;
    padding: 0;
    background-color: var(--background-color);
    color: var(--text-color);
    line-height: 1.6;
    -webkit-font-smoothing: antialiased;
    -moz-osx-font-smoothing: grayscale;
}

.container {
    max-width: 1200px;
    margin: 0 auto;
    padding: 20px;
}

a {
    color: var(--primary-color);
    text-decoration: none;
}

a:hover {
    text-decoration: underline;
}

/* Header */
.main-header {
    background-color: var(--card-background);
    padding: 15px 0;
    border-bottom: 1px solid var(--border-color);
}

.main-header .container {
    display: flex;
    justify-content: space-between;
    align-items: center;
}

.main-header h1 {
    margin: 0;
    font-size: 2.2em;
    color: var(--primary-color);
    text-transform: uppercase;
    letter-spacing: 2px;
}

.main-header h1 a {
    color: var(--primary-color);
    text-decoration: none;
}

.main-header h1 a:hover {
    text-decoration: none;
    opacity: 0.9;
}

.main-header nav a {
    margin-left: 20px;
    font-size: 1.1em;
    color: var(--text-color);
    transition: color 0.3s ease;
}

.main-header nav a:hover {
    color: var(--primary-color);
    text-decoration: none;
}

/* Section Titles */
.section-title, .video-page-title {
    font-size: 2em;
    color: var(--text-color);
    margin-top: 40px;
    margin-bottom: 30px;
    border-bottom: 2px solid var(--primary-color);
    padding-bottom: 10px;
}

/* Video Grid (Homepage) */
.video-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
    gap: 30px;
    margin-top: 20px;
}

.video-card {
    background-color: var(--card-background);
    border-radius: 8px;
    overflow: hidden;
    box-shadow: 0 4px 15px rgba(0, 0, 0, 0.4);
    transition: transform 0.3s ease, box-shadow 0.3s ease;
    text-decoration: none;
    color: inherit;
    display: flex;
    flex-direction: column;
}

.video-card:hover {
    transform: translateY(-5px);
    box-shadow: 0 8px 25px rgba(0, 0, 0, 0.6);
}

.video-thumbnail {
    width: 100%;
    height: 180px; /* Fixed height for thumbnails */
    object-fit: cover;
    display: block;
    border-bottom: 1px solid var(--border-color);
}

.video-card-content {
    padding: 15px;
    display: flex;
    flex-direction: column;
    flex-grow: 1;
}

.video-card .video-title {
    font-size: 1.3em;
    margin: 0 0 5px 0;
    color: var(--text-color);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

.video-card .video-description {
    font-size: 0.9em;
    color: #a0a0a0;
    margin: 0;
    flex-grow: 1; /* Pushes footer down if description is short */
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
}

/* Video Player Page */
.video-player-page {
    padding-top: 30px;
    padding-bottom: 50px;
}

.video-container {
    position: relative;
    width: 100%;
    padding-bottom: 56.25%; /* 16:9 Aspect Ratio */
    height: 0;
    background-color: #000;
    border-radius: 8px;
    overflow: hidden;
    box-shadow: 0 4px 20px rgba(0, 0, 0, 0.7);
    margin-bottom: 30px;
}

.main-video {
    position: absolute;
    top: 0;
    left: 0;
    width: 100%;
    height: 100%;
    object-fit: contain; /* Ensures video fits within container without cropping */
}

.video-page-description {
    font-size: 1.1em;
    color: #ccc;
    margin-top: 20px;
    line-height: 1.8;
}

/* Footer */
.main-footer {
    background-color: var(--card-background);
    color: #888;
    text-align: center;
    padding: 20px 0;
    border-top: 1px solid var(--border-color);
    margin-top: 50px;
}

/* Responsive Design */
@media (max-width: 768px) {
    .main-header .container {
        flex-direction: column;
        text-align: center;
    }

    .main-header nav {
        margin-top: 15px;
    }

    .main-header nav a {
        margin: 0 10px;
    }

    .video-grid {
        grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
    }
}

@media (max-width: 480px) {
    .main-header h1 {
        font-size: 1.8em;
    }

    .section-title, .video-page-title {
        font-size: 1.6em;
    }

    .video-grid {
        grid-template-columns: 1fr;
    }

    .container {
        padding: 15px;
    }
}
"""


# --- Write files ---

# app.py
with open(WORKSPACE_ROOT / "app.py", "w", encoding="utf-8") as f:
    f.write(APP_PY_CONTENT)

# index.html
with open(WORKSPACE_ROOT / "index.html", "w", encoding="utf-8") as f:
    f.write(INDEX_HTML_CONTENT)

# video_template.html
with open(WORKSPACE_ROOT / "video_template.html", "w", encoding="utf-8") as f:
    f.write(VIDEO_TEMPLATE_HTML_CONTENT)

# style.css
with open(WORKSPACE_ROOT / "style.css", "w", encoding="utf-8") as f:
    f.write(STYLE_CSS_CONTENT)

# Placeholder video files
for video in VIDEO_METADATA:
    video_path = VIDEOS_DIR / video["file"]
    with open(video_path, "wb") as f:
        # Write 1KB of null bytes as a placeholder
        f.write(b"\x00" * 1024)

# Placeholder thumbnail images
for video in VIDEO_METADATA:
    thumbnail_path = THUMBNAILS_DIR / video["thumbnail"]
    with open(thumbnail_path, "wb") as f:
        # Write 0.5KB of null bytes as a placeholder
        f.write(b"\x00" * 512)

print("ARTIFACT: workspace/app.py")