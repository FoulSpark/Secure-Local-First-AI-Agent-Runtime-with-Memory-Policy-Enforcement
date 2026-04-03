from flask import Flask, render_template, request, redirect, url_for, send_from_directory
import json
import os
from pathlib import Path

app = Flask(__name__)

# Configuration paths (relative to app.py)
VIDEO_FILES_DIR = Path("videos")
THUMBNAILS_STATIC_DIR = Path("static/thumbnails")
METADATA_FILE = Path("videos.json")

# Ensure necessary directories exist on application startup
VIDEO_FILES_DIR.mkdir(exist_ok=True)
THUMBNAILS_STATIC_DIR.mkdir(exist_ok=True)

def load_video_metadata():
    if not METADATA_FILE.exists():
        return {}
    with open(METADATA_FILE, 'r') as f:
        try:
            return json.load(f)
        except json.JSONDecodeError:
            return {}

def save_video_metadata(metadata):
    with open(METADATA_FILE, 'w') as f:
        json.dump(metadata, f, indent=2)

def discover_videos():
    metadata = load_video_metadata()
    
    # Track existing videos in metadata for cleanup later
    known_video_files = set(metadata.keys())
    
    # Discover actual video files in the videos directory
    actual_video_files = set()
    if VIDEO_FILES_DIR.exists():
        for f in os.listdir(VIDEO_FILES_DIR):
            if f.endswith('.mp4'):
                actual_video_files.add(f)
                if f not in metadata:
                    # Add new video with default metadata
                    metadata[f] = {
                        "title": Path(f).stem.replace('_', ' ').title(),
                        "description": "No description available.",
                        "filename": f,
                        "thumbnail": Path(f).stem + ".png" # Default to a specific thumbnail name
                    }
                # Ensure filename is present in metadata
                metadata[f]['filename'] = f # Important if filename was missing or malformed in old metadata
    
    # Remove metadata for video files that no longer exist on disk
    for filename in list(known_video_files):
        if filename not in actual_video_files:
            del metadata[filename]

    save_video_metadata(metadata)
    return metadata

@app.route('/')
def index():
    # Discover and update metadata
    metadata = discover_videos()
    
    videos_for_template = []
    for filename, video_data in metadata.items():
        # Determine the correct thumbnail URL for each video to display
        thumbnail_filename_in_metadata = video_data.get("thumbnail", Path(filename).stem + ".png")
        specific_thumbnail_filepath = THUMBNAILS_STATIC_DIR / thumbnail_filename_in_metadata
        
        if not specific_thumbnail_filepath.exists():
            # If the specific thumbnail doesn't exist, use the placeholder
            video_data["display_thumbnail_url"] = url_for('static', filename='thumbnails/placeholder.png')
        else:
            # Otherwise, use the specific thumbnail
            video_data["display_thumbnail_url"] = url_for('static', filename='thumbnails/' + thumbnail_filename_in_metadata)
            
        videos_for_template.append(video_data)
        
    videos_for_template = sorted(videos_for_template, key=lambda x: x['title'])
    return render_template('index.html', videos=videos_for_template)

@app.route('/watch/<filename>')
def watch_video(filename):
    metadata = load_video_metadata()
    video = metadata.get(filename)
    if not video:
        return redirect(url_for('index')) # Redirect if video not found
    
    # Determine the correct thumbnail URL for the watch page poster
    thumbnail_filename_in_metadata = video.get("thumbnail", Path(filename).stem + ".png")
    specific_thumbnail_filepath = THUMBNAILS_STATIC_DIR / thumbnail_filename_in_metadata
    
    if not specific_thumbnail_filepath.exists():
        video["display_thumbnail_url"] = url_for('static', filename='thumbnails/placeholder.png')
    else:
        video["display_thumbnail_url"] = url_for('static', filename='thumbnails/' + thumbnail_filename_in_metadata)
        
    return render_template('watch.html', video=video)

@app.route('/add', methods=['GET', 'POST'])
def add_video():
    if request.method == 'POST':
        title = request.form['title'].strip()
        description = request.form['description'].strip()
        filename = request.form['filename'].strip()

        if not filename.endswith('.mp4'):
            # Basic validation: filename must end with .mp4
            return render_template('add_video.html', error="Filename must end with .mp4")

        metadata = load_video_metadata()
        metadata[filename] = {
            "title": title if title else Path(filename).stem.replace('_', ' ').title(),
            "description": description if description else "No description available.",
            "filename": filename,
            "thumbnail": Path(filename).stem + ".png" # Assume thumbnail follows naming convention
        }
        save_video_metadata(metadata)
        return redirect(url_for('index'))
    return render_template('add_video.html')

@app.route('/videos/<filename>')
def serve_video(filename):
    # This serves video files from the designated directory.
    # Flask's send_from_directory handles security against directory traversal.
    return send_from_directory(VIDEO_FILES_DIR, filename)

if __name__ == '__main__':
    # Initial discovery and metadata update on app start
    # This populates videos.json with defaults for any existing .mp4 files
    # that don't have metadata yet.
    discover_videos() 
    app.run(debug=True)

# Define base directory for generate_platform.py
BASE_DIR = Path(".")

# Define directories
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"
CSS_DIR = STATIC_DIR / "css"
JS_DIR = STATIC_DIR / "js"
THUMBNAILS_DIR = STATIC_DIR / "thumbnails"
VIDEOS_DATA_DIR = BASE_DIR / "videos" 

# Define files
APP_FILE = BASE_DIR / "app.py"
VIDEOS_JSON = BASE_DIR / "videos.json"
INDEX_HTML = TEMPLATES_DIR / "index.html"
WATCH_HTML = TEMPLATES_DIR / "watch.html"
ADD_VIDEO_HTML = TEMPLATES_DIR / "add_video.html"
STYLE_CSS = CSS_DIR / "style.css"
MAIN_JS = JS_DIR / "main.js" 
PLACEHOLDER_THUMBNAIL = THUMBNAILS_DIR / "placeholder.png"

# Ensure directories exist
for d in [TEMPLATES_DIR, CSS_DIR, JS_DIR, THUMBNAILS_DIR, VIDEOS_DATA_DIR]:
    d.mkdir(parents=True, exist_ok=True)

# Write app.py content (already defined above)
APP_FILE.write_text("""from flask import Flask, render_template, request, redirect, url_for, send_from_directory
import json
import os
from pathlib import Path

app = Flask(__name__)

# Configuration paths (relative to app.py)
VIDEO_FILES_DIR = Path("videos")
THUMBNAILS_STATIC_DIR = Path("static/thumbnails")
METADATA_FILE = Path("videos.json")

# Ensure necessary directories exist on application startup
VIDEO_FILES_DIR.mkdir(exist_ok=True)
THUMBNAILS_STATIC_DIR.mkdir(exist_ok=True)

def load_video_metadata():
    if not METADATA_FILE.exists():
        return {}
    with open(METADATA_FILE, 'r') as f:
        try:
            return json.load(f)
        except json.JSONDecodeError:
            return {}

def save_video_metadata(metadata):
    with open(METADATA_FILE, 'w') as f:
        json.dump(metadata, f, indent=2)

def discover_videos():
    metadata = load_video_metadata()
    
    # Track existing videos in metadata for cleanup later
    known_video_files = set(metadata.keys())
    
    # Discover actual video files in the videos directory
    actual_video_files = set()
    if VIDEO_FILES_DIR.exists():
        for f in os.listdir(VIDEO_FILES_DIR):
            if f.endswith('.mp4'):
                actual_video_files.add(f)
                if f not in metadata:
                    # Add new video with default metadata
                    metadata[f] = {
                        "title": Path(f).stem.replace('_', ' ').title(),
                        "description": "No description available.",
                        "filename": f,
                        "thumbnail": Path(f).stem + ".png" # Default to a specific thumbnail name
                    }
                # Ensure filename is present in metadata
                metadata[f]['filename'] = f # Important if filename was missing or malformed in old metadata
    
    # Remove metadata for video files that no longer exist on disk
    for filename in list(known_video_files):
        if filename not in actual_video_files:
            del metadata[filename]

    save_video_metadata(metadata)
    return metadata

@app.route('/')
def index():
    # Discover and update metadata
    metadata = discover_videos()
    
    videos_for_template = []
    for filename, video_data in metadata.items():
        # Determine the correct thumbnail URL for each video to display
        thumbnail_filename_in_metadata = video_data.get("thumbnail", Path(filename).stem + ".png")
        specific_thumbnail_filepath = THUMBNAILS_STATIC_DIR / thumbnail_filename_in_metadata
        
        if not specific_thumbnail_filepath.exists():
            # If the specific thumbnail doesn't exist, use the placeholder
            video_data["display_thumbnail_url"] = url_for('static', filename='thumbnails/placeholder.png')
        else:
            # Otherwise, use the specific thumbnail
            video_data["display_thumbnail_url"] = url_for('static', filename='thumbnails/' + thumbnail_filename_in_metadata)
            
        videos_for_template.append(video_data)
        
    videos_for_template = sorted(videos_for_template, key=lambda x: x['title'])
    return render_template('index.html', videos=videos_for_template)

@app.route('/watch/<filename>')
def watch_video(filename):
    metadata = load_video_metadata()
    video = metadata.get(filename)
    if not video:
        return redirect(url_for('index')) # Redirect if video not found
    
    # Determine the correct thumbnail URL for the watch page poster
    thumbnail_filename_in_metadata = video.get("thumbnail", Path(filename).stem + ".png")
    specific_thumbnail_filepath = THUMBNAILS_STATIC_DIR / thumbnail_filename_in_metadata
    
    if not specific_thumbnail_filepath.exists():
        video["display_thumbnail_url"] = url_for('static', filename='thumbnails/placeholder.png')
    else:
        video["display_thumbnail_url"] = url_for('static', filename='thumbnails/' + thumbnail_filename_in_metadata)
        
    return render_template('watch.html', video=video)

@app.route('/add', methods=['GET', 'POST'])
def add_video():
    if request.method == 'POST':
        title = request.form['title'].strip()
        description = request.form['description'].strip()
        filename = request.form['filename'].strip()

        if not filename.endswith('.mp4'):
            # Basic validation: filename must end with .mp4
            return render_template('add_video.html', error="Filename must end with .mp4")

        metadata = load_video_metadata()
        metadata[filename] = {
            "title": title if title else Path(filename).stem.replace('_', ' ').title(),
            "description": description if description else "No description available.",
            "filename": filename,
            "thumbnail": Path(filename).stem + ".png" # Assume thumbnail follows naming convention
        }
        save_video_metadata(metadata)
        return redirect(url_for('index'))
    return render_template('add_video.html')

@app.route('/videos/<filename>')
def serve_video(filename):
    # This serves video files from the designated directory.
    # Flask's send_from_directory handles security against directory traversal.
    return send_from_directory(VIDEO_FILES_DIR, filename)

if __name__ == '__main__':
    # Initial discovery and metadata update on app start
    # This populates videos.json with defaults for any existing .mp4 files
    # that don't have metadata yet.
    discover_videos() 
    app.run(debug=True)""")

# Create videos.json
videos_json_content = """{}"""
VIDEOS_JSON.write_text(videos_json_content)

# Create templates
index_html_content = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>MyTube - Home</title>
    <link rel="stylesheet" href="{{ url_for('static', filename='css/style.css') }}">
</head>
<body>
    <div class="container">
        <h1>MyTube</h1>
        <nav>
            <a href="{{ url_for('add_video') }}" class="button">Add New Video Metadata</a>
        </nav>
        <h2>Available Videos</h2>
        <div class="video-grid">
            {% for video in videos %}
            <div class="video-card">
                <a href="{{ url_for('watch_video', filename=video.filename) }}">
                    <img src="{{ video.display_thumbnail_url }}" alt="{{ video.title }}" class="video-thumbnail">
                    <h3>{{ video.title }}</h3>
                    <p>{{ video.description }}</p>
                </a>
            </div>
            {% else %}
            <p>No videos found. Place some .mp4 files in the 'videos/' directory or add metadata.</p>
            {% endfor %}
        </div>
    </div>
</body>
</html>
"""
INDEX_HTML.write_text(index_html_content)

watch_html_content = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-MIME-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>MyTube - {{ video.title }}</title>
    <link rel="stylesheet" href="{{ url_for('static', filename='css/style.css') }}">
</head>
<body>
    <div class="container">
        <nav>
            <a href="{{ url_for('index') }}" class="button">Back to Home</a>
        </nav>
        <h1>{{ video.title }}</h1>
        <p>{{ video.description }}</p>
        <div class="video-player">
            <video controls width="100%" height="auto" poster="{{ video.display_thumbnail_url }}">
                <source src="{{ url_for('serve_video', filename=video.filename) }}" type="video/mp4">
                Your browser does not support the video tag.
            </video>
        </div>
    </div>
</body>
</html>
"""
WATCH_HTML.write_text(watch_html_content)

add_video_html_content = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>MyTube - Add Video</title>
    <link rel="stylesheet" href="{{ url_for('static', filename='css/style.css') }}">
</head>
<body>
    <div class="container">
        <h1>Add New Video Metadata</h1>
        <nav>
            <a href="{{ url_for('index') }}" class="button">Back to Home</a>
        </nav>
        {% if error %}
        <p class="error-message">{{ error }}</p>
        {% endif %}
        <form method="POST" action="{{ url_for('add_video') }}">
            <div class="form-group">
                <label for="title">Video Title:</label>
                <input type="text" id="title" name="title" required>
            </div>
            <div class="form-group">
                <label for="description">Description:</label>
                <textarea id="description" name="description" rows="4"></textarea>
            </div>
            <div class="form-group">
                <label for="filename">Filename (e.g., my_video.mp4):</label>
                <input type="text" id="filename" name="filename" required pattern=".*\\\\.mp4$" title="Filename must end with .mp4">
            </div>
            <button type="submit" class="button">Add Video</button>
        </form>
    </div>
</body>
</html>
"""
ADD_VIDEO_HTML.write_text(add_video_html_content)

# Create static assets
style_css_content = """
:root {
    --primary-color: #e50914; /* Netflix red */
    --background-dark: #141414;
    --text-light: #f5f5f1;
    --card-background: #222;
    --border-color: #333;
    --button-bg: #e50914;
    --button-hover-bg: #f40612;
}

body {
    font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif;
    background-color: var(--background-dark);
    color: var(--text-light);
    margin: 0;
    padding: 20px;
    line-height: 1.6;
}

.container {
    max-width: 1200px;
    margin: 0 auto;
    padding: 20px;
    background-color: #000;
    border-radius: 8px;
    box-shadow: 0 0 15px rgba(0, 0, 0, 0.5);
}

h1, h2, h3 {
    color: var(--primary-color);
    text-align: center;
    margin-bottom: 20px;
}

nav {
    text-align: center;
    margin-bottom: 30px;
}

.button {
    display: inline-block;
    background-color: var(--button-bg);
    color: var(--text-light);
    padding: 10px 20px;
    border-radius: 5px;
    text-decoration: none;
    font-weight: bold;
    transition: background-color 0.3s ease;
}

.button:hover {
    background-color: var(--button-hover-bg);
}

.video-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
    gap: 20px;
    padding: 20px 0;
}

.video-card {
    background-color: var(--card-background);
    border-radius: 8px;
    overflow: hidden;
    box-shadow: 0 4px 8px rgba(0, 0, 0, 0.3);
    transition: transform 0.2s ease, box-shadow 0.2s ease;
}

.video-card:hover {
    transform: translateY(-5px);
    box-shadow: 0 8px 16px rgba(0, 0, 0, 0.5);
}

.video-card a {
    text-decoration: none;
    color: inherit;
    display: block;
    padding-bottom: 15px;
}

.video-thumbnail {
    width: 100%;
    height: 180px; /* Fixed height for thumbnails */
    object-fit: cover; /* Ensures image covers the area */
    display: block;
    border-bottom: 1px solid var(--border-color);
}

.video-card h3 {
    margin: 15px 15px 5px;
    font-size: 1.2em;
    color: var(--text-light);
    text-align: left;
}

.video-card p {
    margin: 0 15px;
    font-size: 0.9em;
    color: #bbb;
    text-align: left;
}

/* Watch page specific styles */
.video-player {
    margin-top: 30px;
    background-color: #000;
    border-radius: 8px;
    overflow: hidden;
    box-shadow: 0 0 20px rgba(0, 0, 0, 0.7);
}

.video-player video {
    display: block;
    width: 100%;
    max-height: 80vh; /* Limit video height */
    background-color: #000;
}

/* Form styles */
form {
    background-color: var(--card-background);
    padding: 30px;
    border-radius: 8px;
    max-width: 600px;
    margin: 30px auto;
    box-shadow: 0 4px 8px rgba(0, 0, 0, 0.3);
}

.form-group {
    margin-bottom: 20px;
}

.form-group label {
    display: block;
    margin-bottom: 8px;
    font-weight: bold;
    color: var(--text-light);
}

.form-group input[type="text"],
.form-group textarea {
    width: calc(100% - 20px);
    padding: 10px;
    border: 1px solid var(--border-color);
    border-radius: 5px;
    background-color: #333;
    color: var(--text-light);
    font-size: 1em;
}

.form-group input[type="text"]:focus,
.form-group textarea:focus {
    outline: none;
    border-color: var(--primary-color);
    box-shadow: 0 0 0 2px rgba(var(--primary-color), 0.5);
}

.form-group textarea {
    resize: vertical;
}

.error-message {
    color: var(--primary-color);
    background-color: rgba(var(--primary-color), 0.1);
    border: 1px solid var(--primary-color);
    padding: 10px;
    margin-bottom: 20px;
    border-radius: 5px;
    text-align: center;
}
"""
STYLE_CSS.write_text(style_css_content)

# main.js (empty, as it's not strictly required by the prompt)
MAIN_JS.write_text("")

# Placeholder thumbnail (minimal 1x1 transparent PNG)
placeholder_png_content = (
    b"\\x89PNG\\r\\n\\x1a\\n\\x00\\x00\\x00\\rIHDR\\x00\\x00\\x00\\x01\\x00\\x00\\x00\\x01\\x08\\x06\\x00\\x00\\x00\\x1f\\x15\\xc4\\x89\\x00\\x00\\x00\\x0cIDATx\\xda\\xed\\xc1\\x01\\x01\\x00\\x00\\x00\\xc2\\xa0\\xf7O\\x8d\\x00\\x00\\x00\\x00IEND\\xaeB`\\x82"
)
with open(PLACEHOLDER_THUMBNAIL, 'wb') as f:
    f.write(placeholder_png_content)

# Final output
print("ARTIFACT: app.py")