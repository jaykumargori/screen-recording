import asyncio
import json
import logging
import os
import uuid
from datetime import datetime
from typing import Dict

from aiortc import RTCPeerConnection, RTCSessionDescription, RTCConfiguration, RTCIceServer
from aiortc.sdp import candidate_from_sdp
from aiortc.contrib.media import MediaRecorder
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Screen Recording API with TURN", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

peer_connections: Dict[str, RTCPeerConnection] = {}
recordings: Dict[str, dict] = {}
active_tracks: Dict[str, any] = {}

os.makedirs("recordings", exist_ok=True)

def create_peer_connection_with_turn():
    """
    Create RTCPeerConnection with TURN servers for 3G reliability.
    Using Metered.ca's free Open Relay TURN servers.
    """
    config = RTCConfiguration(
        iceServers=[
            # STUN servers for initial connectivity
            RTCIceServer(urls='stun:stun.l.google.com:19302'),
            RTCIceServer(urls='stun:stun1.l.google.com:19302'),
            
            # FREE TURN servers from Open Relay Project (Metered.ca)
            # These are public and free to use for testing
            RTCIceServer(
                urls=[
                    'turn:a.relay.metered.ca:80',
                    'turn:a.relay.metered.ca:80?transport=tcp',
                    'turn:a.relay.metered.ca:443',
                    'turns:a.relay.metered.ca:443'
                ],
                username='openrelayproject',
                credential='openrelayproject'
            ),
            # Backup TURN servers
            RTCIceServer(
                urls=[
                    'turn:b.relay.metered.ca:80',
                    'turn:b.relay.metered.ca:80?transport=tcp',
                ],
                username='openrelayproject',
                credential='openrelayproject'
            )
        ]
    )
    return RTCPeerConnection(config)

async def stop_recording_and_notify(client_id: str, recording_id: str, websocket=None):
    """Helper function to stop recording and notify frontend"""
    try:
        if recording_id in recordings:
            recording_info = recordings[recording_id]
            if hasattr(recording_info["recorder"], '_container') and recording_info["recorder"]._container:
                await recording_info["recorder"].stop()
                logger.info(f"Recording stopped for {recording_id}")
                await asyncio.sleep(2)
                
                if hasattr(recording_info["recorder"], '_container') and recording_info["recorder"]._container:
                    try:
                        recording_info["recorder"]._container.close()
                        logger.info(f"Container closed for {recording_id}")
                    except Exception as close_error:
                        logger.warning(f"Error closing container: {close_error}")
                
                await asyncio.sleep(1)
            
            recording_info["status"] = "completed"
            recording_info["end_time"] = datetime.now()
            logger.info(f"Recording {recording_id} marked as completed")
        
        if client_id in peer_connections:
            try:
                pc = peer_connections[client_id]
                await pc.close()
                del peer_connections[client_id]
            except Exception as e:
                logger.warning(f"Error closing peer connection for {client_id}: {e}")
        
        if client_id in active_tracks:
            del active_tracks[client_id]
        
        if websocket:
            try:
                await websocket.send_text(json.dumps({"type": "recording-stopped"}))
            except Exception as e:
                logger.error(f"Error sending notification to frontend: {e}")
                
    except Exception as e:
        logger.error(f"Error in stop_recording_and_notify: {e}")

async def consume_track_frames(track, client_id: str, recording_id: str):
    """Actively consume frames to help maintain connection"""
    frame_count = 0
    logger.info(f"Starting frame consumption for {client_id}")
    
    try:
        while client_id in peer_connections and client_id in active_tracks:
            try:
                frame = await asyncio.wait_for(track.recv(), timeout=5.0)
                frame_count += 1
                
                if frame_count % 30 == 0:
                    logger.debug(f"Consumed {frame_count} frames for {client_id}")
                
                await asyncio.sleep(0.01)
                
            except asyncio.TimeoutError:
                logger.debug(f"Frame receive timeout for {client_id}, continuing...")
                continue
            except Exception as e:
                logger.error(f"Error receiving frame for {client_id}: {e}")
                break
        
        logger.info(f"Stopped frame consumption for {client_id}, total frames: {frame_count}")
        
    except Exception as e:
        logger.error(f"Frame consumption task error for {client_id}: {e}")

async def data_channel_keepalive(data_channel, client_id: str):
    """Send keepalive messages via data channel"""
    keepalive_count = 0
    
    try:
        while client_id in peer_connections:
            try:
                if data_channel.readyState == "open":
                    data_channel.send(f"k{keepalive_count}")
                    keepalive_count += 1
                    
                    if keepalive_count % 10 == 0:
                        logger.debug(f"Sent {keepalive_count} keepalives for {client_id}")
                        
                await asyncio.sleep(1.0)
                
            except Exception as e:
                logger.debug(f"Data channel keepalive error: {e}")
                await asyncio.sleep(1.0)
                
    except Exception as e:
        logger.warning(f"Data channel keepalive task error: {e}")

@app.websocket("/ws/{client_id}")
async def websocket_endpoint(websocket: WebSocket, client_id: str):
    """WebSocket endpoint for WebRTC signaling with TURN support"""
    await websocket.accept()
    logger.info(f"Client {client_id} connected")
    
    try:
        while True:
            data = await websocket.receive_text()
            message = json.loads(data)
            
            if message["type"] == "offer":
                actual_client_id = message.get("client_id", client_id)
                logger.info(f"Received offer from client: {actual_client_id}")
                
                # Create peer connection WITH TURN support
                pc = create_peer_connection_with_turn()
                peer_connections[actual_client_id] = pc
                logger.info(f"Created peer connection with TURN support for {actual_client_id}")
                
                recording_id = str(uuid.uuid4())
                
                # Optimized recorder settings for 3G
                output_path = f"recordings/recording_{recording_id}.mp4"
                recorder = MediaRecorder(
                    output_path,
                    format='mp4',
                    options={
                        'movflags': 'faststart+frag_keyframe+empty_moov',
                        'preset': 'ultrafast',
                        'crf': '28',
                        'maxrate': '500k',
                        'bufsize': '1M',
                        'g': '30',
                        'fflags': '+genpts+igndts',
                        'avoid_negative_ts': 'make_zero',
                        'vsync': 'cfr',
                    }
                )
                
                received_track = None
                
                @pc.on("track")
                def on_track(track):
                    nonlocal received_track
                    logger.info(f"Track received: {track.kind}")
                    if track.kind == "video":
                        received_track = track
                        active_tracks[actual_client_id] = track
                        recorder.addTrack(track)
                        logger.info(f"Track added to recorder for {recording_id}")
                        asyncio.create_task(consume_track_frames(track, actual_client_id, recording_id))
                
                # Monitor connection state
                @pc.on("connectionstatechange")
                def on_connection_state_change():
                    logger.info(f"Connection state: {pc.connectionState}")
                    if pc.connectionState == "connected":
                        if recording_id in recordings and recordings[recording_id]["status"] == "recording":
                            asyncio.create_task(recorder.start())
                            logger.info(f"✅ Recording started for {recording_id} - connection established via TURN")
                    elif pc.connectionState in ["failed", "disconnected", "closed"]:
                        logger.warning(f"WebRTC connection {pc.connectionState} - stopping recording")
                        asyncio.create_task(stop_recording_and_notify(actual_client_id, recording_id, websocket))
                
                # Monitor ICE connection state to see if TURN is being used
                @pc.on("iceconnectionstatechange")
                async def on_ice_state_change():
                    logger.info(f"ICE connection state: {pc.iceConnectionState}")
                    if pc.iceConnectionState == "connected":
                        logger.info(f"✅ ICE connected for {actual_client_id}")
                    elif pc.iceConnectionState == "failed":
                        logger.error(f"❌ ICE connection failed for {actual_client_id}")
                
                # Data channel for keepalive
                data_channel = None
                try:
                    data_channel = pc.createDataChannel("keepalive", ordered=False, maxRetransmits=0)
                    logger.info(f"Created data channel for {actual_client_id}")
                    
                    @data_channel.on("open")
                    def on_datachannel_open():
                        logger.info(f"Data channel opened for {actual_client_id}")
                        asyncio.create_task(data_channel_keepalive(data_channel, actual_client_id))
                    
                except Exception as e:
                    logger.warning(f"Failed to create data channel: {e}")
                
                # WebSocket heartbeat
                async def heartbeat():
                    heartbeat_count = 0
                    while actual_client_id in peer_connections:
                        try:
                            heartbeat_message = {
                                "type": "heartbeat",
                                "client_id": actual_client_id,
                                "timestamp": datetime.now().isoformat(),
                                "count": heartbeat_count
                            }
                            await websocket.send_text(json.dumps(heartbeat_message))
                            heartbeat_count += 1
                            await asyncio.sleep(2.0)  # Less frequent since TURN is more reliable
                        except Exception as e:
                            logger.warning(f"Heartbeat error: {e}")
                            break
                
                asyncio.create_task(heartbeat())
                
                # Set remote description
                offer = RTCSessionDescription(sdp=message["sdp"], type=message["type"])
                await pc.setRemoteDescription(offer)
                
                # Create answer
                answer = await pc.createAnswer()
                await pc.setLocalDescription(answer)
                
                # Send answer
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
                    "websocket": websocket,
                    "last_heartbeat": datetime.now()
                }
                
            elif message["type"] == "ice-candidate":
                actual_client_id = message.get("client_id", client_id)
                if actual_client_id in peer_connections:
                    pc = peer_connections[actual_client_id]
                    candidate_data = message["candidate"]
                    candidate = candidate_from_sdp(candidate_data["candidate"])
                    if "sdpMid" in candidate_data:
                        candidate.sdpMid = candidate_data["sdpMid"]
                    if "sdpMLineIndex" in candidate_data:
                        candidate.sdpMLineIndex = candidate_data["sdpMLineIndex"]
                    await pc.addIceCandidate(candidate)
                    
                    # Log if it's a relay candidate (TURN)
                    if "relay" in candidate_data["candidate"]:
                        logger.info(f"✅ TURN relay candidate added for {actual_client_id}")
                    
            elif message["type"] == "heartbeat-ack":
                actual_client_id = message.get("client_id", client_id)
                for recording_id, recording_info in recordings.items():
                    if recording_info["client_id"] == actual_client_id:
                        recording_info["last_heartbeat"] = datetime.now()
                        break
                
            elif message["type"] == "stop-recording":
                actual_client_id = message.get("client_id", client_id)
                if actual_client_id in peer_connections:
                    pc = peer_connections[actual_client_id]
                    
                    for recording_id, recording_info in recordings.items():
                        if recording_info["client_id"] == actual_client_id:
                            try:
                                await recording_info["recorder"].stop()
                                await asyncio.sleep(3)
                                
                                if hasattr(recording_info["recorder"], '_container') and recording_info["recorder"]._container:
                                    try:
                                        recording_info["recorder"]._container.close()
                                    except Exception as close_error:
                                        logger.warning(f"Error closing container: {close_error}")
                                
                                await asyncio.sleep(1)
                                recording_info["status"] = "completed"
                                recording_info["end_time"] = datetime.now()
                                break
                            except Exception as e:
                                logger.error(f"Error stopping recording: {e}")
                                recording_info["status"] = "completed"
                                recording_info["end_time"] = datetime.now()
                    
                    await pc.close()
                    if actual_client_id in peer_connections:
                        del peer_connections[actual_client_id]
                    if actual_client_id in active_tracks:
                        del active_tracks[actual_client_id]
                    
                    await websocket.send_text(json.dumps({"type": "recording-stopped"}))
                    
    except WebSocketDisconnect:
        logger.info(f"Client {client_id} disconnected")
        if client_id in peer_connections:
            pc = peer_connections[client_id]
            
            for recording_id, recording_info in recordings.items():
                if recording_info["client_id"] == client_id:
                    try:
                        await recording_info["recorder"].stop()
                        await asyncio.sleep(3)
                        
                        if hasattr(recording_info["recorder"], '_container') and recording_info["recorder"]._container:
                            try:
                                recording_info["recorder"]._container.close()
                            except Exception as close_error:
                                logger.warning(f"Error closing container: {close_error}")
                        
                        recording_info["status"] = "completed"
                        recording_info["end_time"] = datetime.now()
                    except Exception as e:
                        logger.error(f"Error cleaning up recording {recording_id}: {e}")
            
            await pc.close()
            del peer_connections[client_id]
            if client_id in active_tracks:
                del active_tracks[client_id]

@app.get("/")
async def root():
    return {
        "message": "Screen Recording API with TURN Support",
        "status": "running",
        "turn_enabled": True,
        "turn_provider": "Metered.ca Open Relay (Free)"
    }

@app.get("/recordings")
async def list_recordings():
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
    if recording_id not in recordings:
        raise HTTPException(status_code=404, detail="Recording not found")
    
    recording = recordings[recording_id]
    if recording["status"] != "completed":
        raise HTTPException(status_code=400, detail="Recording not completed")
    
    if not os.path.exists(recording["output_path"]):
        raise HTTPException(status_code=404, detail="Recording file not found")
    
    try:
        file_size = os.path.getsize(recording["output_path"])
        if file_size == 0:
            raise HTTPException(status_code=400, detail="Recording file is empty")
        
        logger.info(f"Recording {recording_id} file validated successfully")
    except PermissionError:
        raise HTTPException(status_code=409, detail="Recording is still being processed")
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
    if recording_id not in recordings:
        raise HTTPException(status_code=404, detail="Recording not found")
    
    recording = recordings[recording_id]
    if os.path.exists(recording["output_path"]):
        os.remove(recording["output_path"])
    
    del recordings[recording_id]
    return {"message": "Recording deleted successfully"}

if __name__ == "__main__":
    import uvicorn
    logger.info("Starting server with FREE TURN relay support from Metered.ca")
    logger.info("This should work reliably on 3G networks!")
    uvicorn.run(app, host="0.0.0.0", port=8000)