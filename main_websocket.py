#!/usr/bin/env python3
"""
WebSocket-based Screen Recording for 3G Networks
===============================================
This solution uses WebSocket instead of WebRTC to avoid "Consent to send expired" issues
"""

import asyncio
import json
import logging
import os
import uuid
import base64
import time
from datetime import datetime
from typing import Dict, Any
import cv2
import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
import av
from fractions import Fraction

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="WebSocket Screen Recording API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global state
active_connections: Dict[str, WebSocket] = {}
recordings: Dict[str, dict] = {}
recording_writers: Dict[str, Any] = {}

os.makedirs("recordings", exist_ok=True)

class WebSocketVideoWriter:
    """WebSocket-based video writer that handles MediaRecorder chunks and writes WebM/MP4"""
    
    def __init__(self, recording_id: str, output_path: str, mime_type: str = "video/webm"):
        self.recording_id = recording_id
        self.output_path = output_path
        self.mime_type = mime_type
        self.is_recording = False
        self.chunk_count = 0
        self.start_time = time.time()
        
        # File writer for video chunks
        self.output_file = None
        
    def start_recording(self):
        """Start recording"""
        self.is_recording = True
        # Open file for writing video chunks (WebM or MP4)
        self.output_file = open(self.output_path, 'wb')
        logger.info(f"Started WebSocket recording for {self.recording_id} with MIME type: {self.mime_type}")
        
    def stop_recording(self):
        """Stop recording and save file"""
        self.is_recording = False
        
        if self.output_file:
            try:
                self.output_file.close()
                logger.info(f"Video file closed for {self.recording_id}")
            except Exception as e:
                logger.error(f"Error closing video file: {e}")
            finally:
                self.output_file = None
        
        # Wait a moment for file to be written
        time.sleep(1)
        
        logger.info(f"Stopped WebSocket recording for {self.recording_id}")
        
    def add_chunk(self, chunk_data: str):
        """Add video chunk data from MediaRecorder"""
        try:
            # Decode base64 chunk data
            chunk_bytes = base64.b64decode(chunk_data)
            
            # Write chunk directly to file
            if self.output_file:
                self.output_file.write(chunk_bytes)
                self.chunk_count += 1
                
                # Log progress every 10 chunks
                if self.chunk_count % 10 == 0:
                    elapsed = time.time() - self.start_time
                    logger.info(f"Recorded {self.chunk_count} chunks in {elapsed:.1f}s for {self.recording_id}")
                    
        except Exception as e:
            logger.error(f"Error processing chunk for {self.recording_id}: {e}")

@app.websocket("/ws/{client_id}")
async def websocket_endpoint(websocket: WebSocket, client_id: str):
    """WebSocket endpoint for video streaming"""
    await websocket.accept()
    active_connections[client_id] = websocket
    logger.info(f"Client {client_id} connected via WebSocket")
    
    recording_id = None
    video_writer = None
    
    try:
        while True:
            data = await websocket.receive_text()
            message = json.loads(data)
            
            if message["type"] == "start-recording":
                # Start new recording
                recording_id = str(uuid.uuid4())
                
                # Get MIME type and file extension from frontend
                mime_type = message.get("mime_type", "video/webm")
                file_extension = message.get("file_extension", "webm")
                
                output_path = f"recordings/recording_{recording_id}.{file_extension}"
                
                video_writer = WebSocketVideoWriter(recording_id, output_path, mime_type)
                video_writer.start_recording()
                recording_writers[recording_id] = video_writer
                
                recordings[recording_id] = {
                    "recording_id": recording_id,
                    "client_id": client_id,
                    "status": "recording",
                    "start_time": datetime.now().isoformat(),
                    "output_path": output_path
                }
                
                await websocket.send_text(json.dumps({
                    "type": "recording-started",
                    "recording_id": recording_id
                }))
                
                logger.info(f"Started WebSocket recording {recording_id} for client {client_id}")
                
            elif message["type"] == "video-chunk":
                # Handle video chunk data from MediaRecorder
                if video_writer and video_writer.is_recording:
                    video_writer.add_chunk(message["data"])
                    
            elif message["type"] == "stop-recording":
                # Stop recording
                if video_writer:
                    video_writer.stop_recording()
                    if recording_id in recordings:
                        recordings[recording_id]["status"] = "completed"
                        recordings[recording_id]["end_time"] = datetime.now().isoformat()
                    
                    await websocket.send_text(json.dumps({
                        "type": "recording-stopped",
                        "recording_id": recording_id
                    }))
                    
                    logger.info(f"Stopped WebSocket recording {recording_id}")
                    
            elif message["type"] == "ping":
                # Handle ping for keep-alive
                await websocket.send_text(json.dumps({
                    "type": "pong",
                    "timestamp": message.get("timestamp", time.time())
                }))
                
    except WebSocketDisconnect:
        logger.info(f"Client {client_id} disconnected")
    except Exception as e:
        logger.error(f"WebSocket error for {client_id}: {e}")
    finally:
        # Cleanup
        if client_id in active_connections:
            del active_connections[client_id]
        if video_writer:
            video_writer.stop_recording()
            # Wait for file to be written
            time.sleep(2)
        if recording_id and recording_id in recording_writers:
            del recording_writers[recording_id]

@app.get("/")
async def root():
    """API root endpoint"""
    return {
        "message": "WebSocket Screen Recording API",
        "status": "running",
        "frontend_url": "http://localhost:5173",
        "websocket_enabled": True,
        "optimized_for_3g": True,
        "no_consent_expiration": True
    }

@app.get("/api/recordings")
async def list_recordings():
    """List all recordings"""
    return {"recordings": list(recordings.values())}

@app.get("/api/recordings/{recording_id}/download")
async def download_recording(recording_id: str):
    """Download recording file"""
    if recording_id not in recordings:
        raise HTTPException(status_code=404, detail="Recording not found")
    
    recording = recordings[recording_id]
    if recording["status"] != "completed":
        raise HTTPException(status_code=409, detail="Recording still processing")
    
    file_path = recording["output_path"]
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Recording file not found")
    
    # Check if file is valid (not empty and has proper size)
    file_size = os.path.getsize(file_path)
    if file_size < 1024:  # Less than 1KB is likely corrupted
        raise HTTPException(status_code=409, detail="Recording file is corrupted or still being written")
    
    # Determine MIME type based on file extension
    file_extension = os.path.splitext(file_path)[1].lower()
    if file_extension == '.mp4':
        media_type = "video/mp4"
    elif file_extension == '.webm':
        media_type = "video/webm"
    else:
        media_type = "video/webm"  # Default fallback
    
    return FileResponse(file_path, media_type=media_type, filename=f"recording_{recording_id}{file_extension}")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
