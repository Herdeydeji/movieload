"""Server entrypoint: python -m movie_agent.server"""

import uvicorn

def main():
    print("\n=======================================================")
    print("        MOVIELOAD WEB SERVER (FASTAPI + WEBSOCKETS)    ")
    print("=======================================================")
    print(" [+] Starting server on http://0.0.0.0:8000")
    print(" [+] Local Access:  http://localhost:8000")
    print(" [+] API Docs:      http://localhost:8000/docs")
    print(" [+] Web UI:        http://localhost:8000/")
    print("=======================================================\n")
    uvicorn.run(
        "movie_agent.server.app:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        reload_dirs=["movie_agent"],
        reload_excludes=["../frontend/node_modules", "downloads", ".pytest_cache", ".git", "*.log", "tests"],
    )

if __name__ == "__main__":
    main()
