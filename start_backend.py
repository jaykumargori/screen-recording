#!/usr/bin/env python3
"""
Startup script for the Screen Recording Backend
"""
import subprocess
import sys
import os

def main():
    print("🚀 Starting Screen Recording Backend...")
    print("📍 Backend will be available at: http://localhost:8000")
    print("📖 API docs available at: http://localhost:8000/docs")
    print("🛑 Press Ctrl+C to stop the server")
    print("-" * 50)
    
    try:
        # Start the FastAPI server
        subprocess.run([
            sys.executable, "-m", "uvicorn", 
            "main:app", 
            "--reload", 
            "--host", "0.0.0.0", 
            "--port", "8000"
        ])
    except KeyboardInterrupt:
        print("\n🛑 Server stopped by user")
    except Exception as e:
        print(f"❌ Error starting server: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
