import asyncio
import json
import logging
import os
import uuid
from datetime import datetime
from typing import Dict, Optional

import av
from fractions import Fraction
from aiortc import RTCPeerConnection, RTCSessionDescription, RTCIceCandidate, VideoStreamTrack, RTCConfiguration, RTCIceServer
from aiortc.sdp import candidate_from_sdp
from aiortc.contrib.media import MediaPlayer, MediaRecorder
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import cv2
import numpy as np

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Screen Recording API", version="1.0.0")

# CORS middleware for React frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, specify your frontend URL
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Store active peer connections
peer_connections: Dict[str, RTCPeerConnection] = {}
recordings: Dict[str, dict] = {}

# Create recordings directory
os.makedirs("recordings", exist_ok=True)

async def stop_recording_and_notify(client_id: str, recording_id: str, websocket=None):
    """Helper function to stop recording and notify frontend"""
    try:
        if recording_id in recordings:
            recording_info = recordings[recording_id]
            if hasattr(recording_info["recorder"], '_container') and recording_info["recorder"]._container:
                await recording_info["recorder"].stop()
                logger.info(f"Recording stopped for {recording_id}")
                
                # Wait for recorder to finish writing
                await asyncio.sleep(2)
                
                # Force close the container
                if hasattr(recording_info["recorder"], '_container') and recording_info["recorder"]._container:
                    try:
                        recording_info["recorder"]._container.close()
                        logger.info(f"Container closed for {recording_id}")
                    except Exception as close_error:
                        logger.warning(f"Error closing container: {close_error}")
                
                # Wait to ensure file is released
                await asyncio.sleep(1)
            
            recording_info["status"] = "completed"
            recording_info["end_time"] = datetime.now()
            logger.info(f"Recording {recording_id} marked as completed")
        
        # Clean up peer connection
        if client_id in peer_connections:
            try:
                pc = peer_connections[client_id]
                await pc.close()
                del peer_connections[client_id]
            except Exception as e:
                logger.warning(f"Error closing peer connection for {client_id}: {e}")
        
        # Notify frontend if websocket is available
        if websocket:
            try:
                await websocket.send_text(json.dumps({"type": "recording-stopped"}))
            except Exception as e:
                logger.error(f"Error sending notification to frontend: {e}")
                
    except Exception as e:
        logger.error(f"Error in stop_recording_and_notify: {e}")

class ScreenRecorderTrack(VideoStreamTrack):
    """Custom video track for screen recording with optimization"""
    
    def __init__(self, recording_id: str):
        super().__init__()
        self.recording_id = recording_id
        self.frame_count = 0
        self.start_time = None
        self.fps = 30  # Target FPS
        self.frame_interval = 1.0 / self.fps
        self.frame_buffer = []
        self.max_buffer_size = 150  # Buffer 5 seconds at 30fps
        self.connection_ready = False
        self.keep_alive_frames = 0  # Counter for keep-alive frames
        
    async def recv(self):
        """Receive and process video frames with buffering"""
        if self.start_time is None:
            self.start_time = asyncio.get_event_loop().time()
        
        # Calculate frame timing for consistent FPS
        current_time = asyncio.get_event_loop().time()
        elapsed = current_time - self.start_time
        expected_frame = int(elapsed * self.fps)
        
        # Always send frames to keep connection alive, even if we're ahead
        self.frame_count = max(self.frame_count, expected_frame)
        
        # Create a more realistic frame with some content to keep connection alive
        pts = int(self.frame_count * 1000000 / self.fps)
        
        # Create a frame with some visual content instead of empty black
        frame_data = np.zeros((720, 1280, 3), dtype=np.uint8)
        
        # Add some visual content to make it more realistic
        frame_data[100:200, 100:200] = [255, 0, 0]  # Red square
        frame_data[300:400, 300:400] = [0, 255, 0]  # Green square
        frame_data[500:600, 500:600] = [0, 0, 255]  # Blue square
        
        # Add timestamp text area
        frame_data[50:100, 50:800] = [128, 128, 128]  # Gray background for text
        
        # Add keep-alive indicator
        if self.keep_alive_frames % 10 == 0:  # Every 10th frame
            frame_data[600:700, 600:700] = [255, 255, 0]  # Yellow keep-alive indicator
        
        self.keep_alive_frames += 1
        
        frame = av.VideoFrame.from_ndarray(frame_data, format="bgr24")
        frame.pts = pts
        frame.time_base = Fraction(1, 1000000)
        
        # Buffer frames if connection is not ready
        if not self.connection_ready:
            self.frame_buffer.append(frame)
            if len(self.frame_buffer) > self.max_buffer_size:
                self.frame_buffer.pop(0)  # Remove oldest frame
        else:
            # If connection is ready, process buffered frames first
            if self.frame_buffer:
                buffered_frame = self.frame_buffer.pop(0)
                return buffered_frame
        
        return frame
        
        # Wait for next frame
        await asyncio.sleep(self.frame_interval)
        return await self.recv()
    
    def set_connection_ready(self):
        """Mark connection as ready to start processing buffered frames"""
        self.connection_ready = True
        logger.info(f"Connection ready for {self.recording_id}, {len(self.frame_buffer)} frames buffered")

@app.websocket("/ws/{client_id}")
async def websocket_endpoint(websocket: WebSocket, client_id: str):
    """WebSocket endpoint for WebRTC signaling"""
    await websocket.accept()
    logger.info(f"Client {client_id} connected")
    
    try:
        while True:
            data = await websocket.receive_text()
            message = json.loads(data)
            
            if message["type"] == "offer":
                # Use client_id from message if provided, otherwise use the WebSocket client_id
                actual_client_id = message.get("client_id", client_id)
                logger.info(f"Received offer from client: {actual_client_id}")
                
                # Create peer connection with better configuration
                config = RTCConfiguration(
                    iceServers=[
                        RTCIceServer(urls='stun:stun.l.google.com:19302'),
                        RTCIceServer(urls='stun:stun1.l.google.com:19302')
                    ]
                )
                pc = RTCPeerConnection(config)
                peer_connections[actual_client_id] = pc
                logger.info(f"Created peer connection for {actual_client_id}")
                
                # Create screen recorder track
                recording_id = str(uuid.uuid4())
                screen_track = ScreenRecorderTrack(recording_id)
                
                # Add track to peer connection
                pc.addTrack(screen_track)
                
                # Set up media recorder with proper configuration and buffering
                output_path = f"recordings/recording_{recording_id}.mp4"
                recorder = MediaRecorder(
                    output_path,
                    format='mp4',
                    options={
                        'movflags': 'faststart',
                        'preset': 'ultrafast',
                        'crf': '23',
                        'maxrate': '2M',
                        'bufsize': '8M',  # Increased buffer size
                        'g': '30',  # Keyframe interval
                        'fflags': '+genpts',  # Generate presentation timestamps
                        'avoid_negative_ts': 'make_zero'  # Handle negative timestamps
                    }
                )
                
                # Handle incoming video track
                @pc.on("track")
                def on_track(track):
                    logger.info(f"Track received: {track.kind}")
                    if track.kind == "video":
                        recorder.addTrack(track)
                        logger.info(f"Track added to recorder for {recording_id}, waiting for connection...")
                
                # Monitor connection state for network issues
                @pc.on("connectionstatechange")
                def on_connection_state_change():
                    logger.info(f"Connection state: {pc.connectionState}")
                    if pc.connectionState == "connected":
                        # Mark track as ready and start recording when connection is fully established
                        if recording_id in recordings and recordings[recording_id]["status"] == "recording":
                            # Mark the track as ready to process buffered frames
                            if hasattr(screen_track, 'set_connection_ready'):
                                screen_track.set_connection_ready()
                            asyncio.create_task(recorder.start())
                            logger.info(f"Recording started for {recording_id} - connection established")
                    elif pc.connectionState in ["failed", "disconnected", "closed"]:
                        logger.warning(f"WebRTC connection {pc.connectionState} - stopping recording")
                        # Stop recording and notify frontend immediately
                        asyncio.create_task(stop_recording_and_notify(actual_client_id, recording_id, websocket))
                
                # Create data channel for keep-alive
                data_channel = None
                try:
                    data_channel = pc.createDataChannel("keepalive")
                    logger.info(f"Created data channel for {actual_client_id}")
                except Exception as e:
                    logger.warning(f"Failed to create data channel: {e}")
                
                # Add heartbeat mechanism with media keep-alive
                async def heartbeat():
                    heartbeat_count = 0
                    while actual_client_id in peer_connections and pc.connectionState in ["connected", "connecting"]:
                        try:
                            if pc.connectionState == "connected":
                                # Send heartbeat via WebSocket to keep connection alive
                                try:
                                    heartbeat_message = {
                                        "type": "heartbeat",
                                        "client_id": actual_client_id,
                                        "timestamp": datetime.now().isoformat(),
                                        "count": heartbeat_count
                                    }
                                    await websocket.send_text(json.dumps(heartbeat_message))
                                    logger.debug(f"Sent heartbeat #{heartbeat_count} for {actual_client_id}")
                                    
                                    # Also send a data channel message to keep WebRTC media channel alive
                                    if data_channel and data_channel.readyState == "open":
                                        try:
                                            data_channel.send(f"keepalive-{heartbeat_count}")
                                            logger.debug(f"Sent WebRTC keepalive #{heartbeat_count}")
                                        except Exception as data_error:
                                            logger.debug(f"Data channel send failed: {data_error}")
                                    
                                    heartbeat_count += 1
                                        
                                except Exception as heartbeat_error:
                                    logger.warning(f"Heartbeat send failed: {heartbeat_error}")
                                    break
                            
                            await asyncio.sleep(2)  # Send heartbeat every 2 seconds for aggressive keep-alive
                        except Exception as e:
                            logger.warning(f"Heartbeat error: {e}")
                            break
                
                # Start heartbeat task
                asyncio.create_task(heartbeat())
                
                # Add aggressive keep-alive task for WebRTC
                async def webrtc_keepalive():
                    keepalive_count = 0
                    while actual_client_id in peer_connections and pc.connectionState in ["connected", "connecting"]:
                        try:
                            if pc.connectionState == "connected":
                                # Send a keep-alive frame through the track
                                try:
                                    # Force the track to generate a frame
                                    if hasattr(screen_track, 'recv'):
                                        await screen_track.recv()
                                    keepalive_count += 1
                                    logger.debug(f"Sent WebRTC keepalive frame #{keepalive_count}")
                                except Exception as frame_error:
                                    logger.debug(f"Keepalive frame failed: {frame_error}")
                            
                            await asyncio.sleep(1)  # Send keepalive frame every second
                        except Exception as e:
                            logger.warning(f"WebRTC keepalive error: {e}")
                            break
                
                # Start WebRTC keepalive task
                asyncio.create_task(webrtc_keepalive())
                
                # Add periodic recording health check with heartbeat monitoring
                last_heartbeat_ack = datetime.now()
                async def recording_health_check():
                    nonlocal last_heartbeat_ack
                    while actual_client_id in peer_connections and recording_id in recordings:
                        try:
                            if recordings[recording_id]["status"] == "recording":
                                current_time = datetime.now()
                                time_diff = (current_time - recordings[recording_id]["start_time"]).total_seconds()
                                
                                # Check if connection is still active
                                if pc.connectionState == "connected":
                                    # Check if we've received heartbeat acks recently
                                    heartbeat_timeout = (current_time - last_heartbeat_ack).total_seconds()
                                    if heartbeat_timeout > 15:  # 15 seconds without heartbeat ack for 3G
                                        logger.warning(f"Recording {recording_id} heartbeat timeout for {heartbeat_timeout}s, stopping...")
                                        await stop_recording_and_notify(actual_client_id, recording_id, websocket)
                                        break
                                else:
                                    # Connection lost, check if it's been too long
                                    inactive_time = (current_time - last_heartbeat_ack).total_seconds()
                                    if inactive_time > 10:  # 10 seconds of inactivity for 3G
                                        logger.warning(f"Recording {recording_id} connection lost for {inactive_time}s, stopping...")
                                        await stop_recording_and_notify(actual_client_id, recording_id, websocket)
                                        break
                                
                                # If recording has been running for more than 10 minutes, check connection
                                if time_diff > 600 and pc.connectionState not in ["connected"]:
                                    logger.warning(f"Recording {recording_id} appears stuck, stopping...")
                                    await stop_recording_and_notify(actual_client_id, recording_id, websocket)
                                    break
                            
                            await asyncio.sleep(2)  # Check every 2 seconds for 3G
                        except Exception as e:
                            logger.warning(f"Health check error: {e}")
                            break
                
                # Start health check task
                asyncio.create_task(recording_health_check())
                
                # Set remote description
                offer = RTCSessionDescription(sdp=message["sdp"], type=message["type"])
                await pc.setRemoteDescription(offer)
                
                # Create answer
                answer = await pc.createAnswer()
                await pc.setLocalDescription(answer)
                
                # Send answer back to client
                answer_message = {
                    "type": "answer",
                    "sdp": answer.sdp
                }
                await websocket.send_text(json.dumps(answer_message))
                logger.info(f"Sent answer to client: {actual_client_id}")
                
                # Store recording info
                recordings[recording_id] = {
                    "recording_id": recording_id,
                    "client_id": actual_client_id,
                    "start_time": datetime.now(),
                    "output_path": output_path,
                    "recorder": recorder,
                    "status": "recording",
                    "websocket": websocket
                }
                
            elif message["type"] == "ice-candidate":
                # Handle ICE candidate
                actual_client_id = message.get("client_id", client_id)
                logger.info(f"Received ICE candidate for client: {actual_client_id}")
                if actual_client_id in peer_connections:
                    pc = peer_connections[actual_client_id]
                    candidate_data = message["candidate"]
                    # Use candidate_from_sdp helper function for proper parsing
                    candidate = candidate_from_sdp(candidate_data["candidate"])
                    if "sdpMid" in candidate_data:
                        candidate.sdpMid = candidate_data["sdpMid"]
                    if "sdpMLineIndex" in candidate_data:
                        candidate.sdpMLineIndex = candidate_data["sdpMLineIndex"]
                    await pc.addIceCandidate(candidate)
                    logger.info(f"Added ICE candidate for {actual_client_id}")
                else:
                    logger.warning(f"No peer connection found for client: {actual_client_id}")
                    
            elif message["type"] == "heartbeat-ack":
                # Handle heartbeat acknowledgment
                actual_client_id = message.get("client_id", client_id)
                logger.debug(f"Received heartbeat ack from {actual_client_id}")
                # Update last heartbeat time for this client
                if actual_client_id in peer_connections:
                    # Find the recording and update heartbeat time
                    for recording_id, recording_info in recordings.items():
                        if recording_info["client_id"] == actual_client_id:
                            recording_info["last_heartbeat"] = datetime.now()
                            break
                
            elif message["type"] == "stop-recording":
                # Stop recording with proper cleanup
                actual_client_id = message.get("client_id", client_id)
                if actual_client_id in peer_connections:
                    pc = peer_connections[actual_client_id]
                    
                    # Find and stop the recording first
                    for recording_id, recording_info in recordings.items():
                        if recording_info["client_id"] == actual_client_id:
                            try:
                                # Stop the recorder and wait for it to complete
                                await recording_info["recorder"].stop()
                                logger.info(f"Recording stopped for {recording_id}")
                                
                                # Wait longer for the recorder to finish writing all data
                                await asyncio.sleep(3)
                                
                                # Force close the container to release the file
                                if hasattr(recording_info["recorder"], '_container') and recording_info["recorder"]._container:
                                    try:
                                        recording_info["recorder"]._container.close()
                                        logger.info(f"Container closed for {recording_id}")
                                    except Exception as close_error:
                                        logger.warning(f"Error closing container: {close_error}")
                                
                                # Wait a bit more to ensure file is released
                                await asyncio.sleep(1)
                                
                                recording_info["status"] = "completed"
                                recording_info["end_time"] = datetime.now()
                                logger.info(f"Recording {recording_id} marked as completed")
                                break
                            except Exception as e:
                                logger.error(f"Error stopping recording: {e}")
                                # Mark as completed anyway to avoid hanging
                                recording_info["status"] = "completed"
                                recording_info["end_time"] = datetime.now()
                    
                    # Close peer connection after recording is stopped
                    await pc.close()
                    if actual_client_id in peer_connections:
                        del peer_connections[actual_client_id]
                    
                    await websocket.send_text(json.dumps({"type": "recording-stopped"}))
                    
    except WebSocketDisconnect:
        logger.info(f"Client {client_id} disconnected")
        if client_id in peer_connections:
            pc = peer_connections[client_id]
            
            # Clean up any active recordings for this client
            for recording_id, recording_info in recordings.items():
                if recording_info["client_id"] == client_id:
                    try:
                        await recording_info["recorder"].stop()
                        logger.info(f"Recording stopped due to disconnect: {recording_id}")
                        
                        # Wait for recorder to finish writing
                        await asyncio.sleep(3)
                        
                        # Force close the container
                        if hasattr(recording_info["recorder"], '_container') and recording_info["recorder"]._container:
                            try:
                                recording_info["recorder"]._container.close()
                                logger.info(f"Container closed for {recording_id}")
                            except Exception as close_error:
                                logger.warning(f"Error closing container: {close_error}")
                        
                        # Wait to ensure file is released
                        await asyncio.sleep(1)
                        
                        recording_info["status"] = "completed"
                        recording_info["end_time"] = datetime.now()
                        logger.info(f"Recording {recording_id} completed due to disconnect")
                    except Exception as e:
                        logger.error(f"Error cleaning up recording {recording_id}: {e}")
                        recording_info["status"] = "completed"
                        recording_info["end_time"] = datetime.now()
            
            await pc.close()
            del peer_connections[client_id]

async def check_stale_recordings():
    """Check for stale recordings and stop them"""
    current_time = datetime.now()
    stale_recordings = []
    
    for recording_id, recording_info in recordings.items():
        if recording_info["status"] == "recording":
            # Check if recording has been running for more than 10 minutes without activity
            time_diff = (current_time - recording_info["start_time"]).total_seconds()
            if time_diff > 600:  # 10 minutes
                stale_recordings.append((recording_id, recording_info))
    
    for recording_id, recording_info in stale_recordings:
        logger.warning(f"Stopping stale recording: {recording_id}")
        await stop_recording_and_notify(
            recording_info["client_id"], 
            recording_id, 
            recording_info.get("websocket")
        )

@app.get("/")
async def root():
    """Root endpoint"""
    # Check for stale recordings
    await check_stale_recordings()
    return {"message": "Screen Recording API", "status": "running"}

@app.get("/recordings")
async def list_recordings():
    """List all recordings"""
    # Filter out non-serializable objects for JSON response
    serializable_recordings = []
    for recording_id, recording_info in recordings.items():
        serializable_recording = {
            "recording_id": recording_info.get("recording_id"),
            "client_id": recording_info.get("client_id"),
            "start_time": recording_info.get("start_time"),
            "end_time": recording_info.get("end_time"),
            "output_path": recording_info.get("output_path"),
            "status": recording_info.get("status")
        }
        serializable_recordings.append(serializable_recording)
    
    return {"recordings": serializable_recordings}

@app.get("/recordings/{recording_id}/download")
async def download_recording(recording_id: str):
    """Download a specific recording"""
    if recording_id not in recordings:
        raise HTTPException(status_code=404, detail="Recording not found")
    
    recording = recordings[recording_id]
    if recording["status"] != "completed":
        raise HTTPException(status_code=400, detail="Recording not completed")
    
    if not os.path.exists(recording["output_path"]):
        raise HTTPException(status_code=404, detail="Recording file not found")
    
    # Check if file is valid and available
    try:
        file_size = os.path.getsize(recording["output_path"])
        if file_size == 0:
            raise HTTPException(status_code=400, detail="Recording file is empty")
        
        # Try to open the file to check if it's accessible (not locked)
        with open(recording["output_path"], 'rb') as f:
            header = f.read(8)
            if not header.startswith(b'\x00\x00\x00\x20ftypmp41'):
                logger.warning(f"Recording {recording_id} may be corrupted")
        
        logger.info(f"Recording {recording_id} file validated successfully")
    except PermissionError:
        logger.warning(f"Recording {recording_id} file is still being written")
        raise HTTPException(status_code=409, detail="Recording is still being processed, please wait")
    except Exception as e:
        logger.error(f"Error validating recording file: {e}")
        raise HTTPException(status_code=400, detail="Recording file is not accessible")
    
    return FileResponse(
        recording["output_path"],
        media_type="video/mp4",
        filename=f"recording_{recording_id}.mp4"
    )

@app.delete("/recordings/{recording_id}")
async def delete_recording(recording_id: str):
    """Delete a specific recording"""
    if recording_id not in recordings:
        raise HTTPException(status_code=404, detail="Recording not found")
    
    recording = recordings[recording_id]
    if os.path.exists(recording["output_path"]):
        os.remove(recording["output_path"])
    
    del recordings[recording_id]
    return {"message": "Recording deleted successfully"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
