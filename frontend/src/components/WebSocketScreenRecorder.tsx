import React, { useState, useRef, useCallback, useEffect } from 'react'
import './ScreenRecorder.css'

interface RecordingState {
  isRecording: boolean
  isPaused: boolean
  duration: number
  error: string | null
}

const WebSocketScreenRecorder: React.FC = () => {
  const [recordingState, setRecordingState] = useState<RecordingState>({
    isRecording: false,
    isPaused: false,
    duration: 0,
    error: null
  })
  
  const [recordings, setRecordings] = useState<any[]>([])
  const [isConnected, setIsConnected] = useState(false)
  const [connectionStatus, setConnectionStatus] = useState<string>('disconnected')
  const [lastPing, setLastPing] = useState<Date | null>(null)
  
  const wsRef = useRef<WebSocket | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const clientId = useRef<string>(`client_${Date.now()}`)
  const mediaRecorderRef = useRef<MediaRecorder | null>(null)
  const pingIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const currentRecordingId = useRef<string | null>(null)

  // Initialize WebSocket connection
  useEffect(() => {
    const connectWebSocket = () => {
      try {
        wsRef.current = new WebSocket(`ws://localhost:8000/ws/${clientId.current}`)
        
        wsRef.current.onopen = () => {
          console.log('WebSocket connected')
          setIsConnected(true)
          setConnectionStatus('connected')
        }
        
        wsRef.current.onmessage = (event) => {
          const message = JSON.parse(event.data)
          handleWebSocketMessage(message)
        }
        
        wsRef.current.onclose = () => {
          console.log('WebSocket disconnected')
          setIsConnected(false)
          setConnectionStatus('disconnected')
          // Attempt to reconnect after 3 seconds
          setTimeout(connectWebSocket, 3000)
        }
        
        wsRef.current.onerror = (error) => {
          console.error('WebSocket error:', error)
          setRecordingState(prev => ({ ...prev, error: 'Connection error' }))
        }
      } catch (error) {
        console.error('Failed to connect WebSocket:', error)
        setRecordingState(prev => ({ ...prev, error: 'Failed to connect' }))
      }
    }
    
    connectWebSocket()
    
    return () => {
      if (wsRef.current) {
        wsRef.current.close()
      }
    }
  }, [])

  const handleWebSocketMessage = useCallback(async (message: any) => {
    switch (message.type) {
      case 'recording-started':
        console.log('Recording started:', message.recording_id)
        currentRecordingId.current = message.recording_id
        setRecordingState(prev => ({ ...prev, isRecording: true, duration: 0, error: null }))
        break
      case 'recording-stopped':
        console.log('Recording stopped:', message.recording_id)
        setRecordingState(prev => ({ ...prev, isRecording: false, isPaused: false }))
        currentRecordingId.current = null
        if (intervalRef.current) {
          clearInterval(intervalRef.current)
          intervalRef.current = null
        }
        fetchRecordings()
        break
      case 'pong':
        setLastPing(new Date())
        break
      default:
        console.log('Unknown message type:', message.type)
    }
  }, [])

  const startScreenCapture = async () => {
    try {
      // Reset recording state
      setRecordingState({
        isRecording: false,
        isPaused: false,
        duration: 0,
        error: null
      })
      
      // Clean up any existing stream first
      if (streamRef.current) {
        streamRef.current.getTracks().forEach(track => track.stop())
        streamRef.current = null
      }
      
      // Clear any existing timers
      if (intervalRef.current) {
        clearInterval(intervalRef.current)
        intervalRef.current = null
      }
      if (pingIntervalRef.current) {
        clearInterval(pingIntervalRef.current)
        pingIntervalRef.current = null
      }
      
      // Generate new client ID for this recording session
      const newClientId = `client_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`
      clientId.current = newClientId
      
      // Request fresh screen capture permission
      // Detect network speed and adjust quality accordingly
      const connection = (navigator as any).connection || (navigator as any).mozConnection || (navigator as any).webkitConnection;
      const isSlowNetwork = connection && (connection.effectiveType === '3g' || connection.effectiveType === 'slow-2g');
      const is3G = connection && connection.effectiveType === '3g';
      
      const stream = await navigator.mediaDevices.getDisplayMedia({
        video: {
          width: { ideal: is3G ? 640 : (isSlowNetwork ? 1280 : 1920), max: is3G ? 640 : (isSlowNetwork ? 1280 : 1920) },
          height: { ideal: is3G ? 480 : (isSlowNetwork ? 720 : 1080), max: is3G ? 480 : (isSlowNetwork ? 720 : 1080) },
          frameRate: { ideal: is3G ? 10 : (isSlowNetwork ? 15 : 30), max: is3G ? 10 : (isSlowNetwork ? 15 : 60) }
        },
        audio: true
      })
      
      // Store the new stream
      streamRef.current = stream
      
      // Detect best MIME type for current browser
      const getBestMimeType = () => {
        const types = [
          'video/webm;codecs=vp8,opus',  // Chrome, Firefox
          'video/webm;codecs=vp9,opus',  // Chrome (better compression)
          'video/mp4;codecs=h264,aac',   // Safari, Edge
          'video/webm',                  // Fallback
          'video/mp4'                    // Fallback
        ]
        
        for (const type of types) {
          if (MediaRecorder.isTypeSupported(type)) {
            console.log(`Using MIME type: ${type}`)
            return type
          }
        }
        
        console.warn('No supported MIME type found, using default')
        return 'video/webm'
      }
      
      const mimeType = getBestMimeType()
      const fileExtension = mimeType.includes('mp4') ? 'mp4' : 'webm'
      
      // Start recording on backend
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({
          type: 'start-recording',
          client_id: newClientId,
          mime_type: mimeType,
          file_extension: fileExtension
        }))
      }
      
      const mediaRecorder = new MediaRecorder(stream, {
        mimeType: mimeType,
        videoBitsPerSecond: is3G ? 500000 : (isSlowNetwork ? 1000000 : 2000000) // 3G: 500kbps, Slow 4G: 1Mbps, Fast: 2Mbps
      })
      
      mediaRecorderRef.current = mediaRecorder
      
      // Handle data available event
      mediaRecorder.ondataavailable = (event) => {
        if (event.data.size > 0 && wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
          // Convert blob to base64 and send
          const reader = new FileReader()
          reader.onload = () => {
            const base64Data = (reader.result as string).split(',')[1]
            wsRef.current!.send(JSON.stringify({
              type: 'video-chunk',
              data: base64Data,
              timestamp: Date.now()
            }))
          }
          reader.readAsDataURL(event.data)
        }
      }
      
      // Start recording with small time slices for real-time streaming
      mediaRecorder.start(100) // 100ms chunks for real-time streaming
      
      // Start recording timer
      intervalRef.current = setInterval(() => {
        setRecordingState(prev => ({ ...prev, duration: prev.duration + 1 }))
      }, 1000)
      
      // Start ping for keep-alive (WebSocket doesn't have consent expiration!)
      pingIntervalRef.current = setInterval(() => {
        if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
          wsRef.current.send(JSON.stringify({
            type: 'ping',
            timestamp: Date.now()
          }))
        }
      }, 5000) // Ping every 5 seconds - much less aggressive than WebRTC
      
      console.log('WebSocket screen capture started')
      
    } catch (error) {
      console.error('Failed to start screen capture:', error)
      setRecordingState(prev => ({ 
        ...prev, 
        error: error instanceof Error ? error.message : 'Failed to start recording' 
      }))
    }
  }

  const stopScreenCapture = async () => {
    try {
      // Send stop signal to backend
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({
          type: 'stop-recording',
          client_id: clientId.current
        }))
      }
      
      // Stop local stream
      if (streamRef.current) {
        streamRef.current.getTracks().forEach(track => track.stop())
        streamRef.current = null
      }
      
      // Clear timers
      if (intervalRef.current) {
        clearInterval(intervalRef.current)
        intervalRef.current = null
      }
      if (pingIntervalRef.current) {
        clearInterval(pingIntervalRef.current)
        pingIntervalRef.current = null
      }
      
      // Stop MediaRecorder
      if (mediaRecorderRef.current && mediaRecorderRef.current.state === 'recording') {
        mediaRecorderRef.current.stop()
        mediaRecorderRef.current = null
      }
      
      console.log('WebSocket screen capture stopped')
      
    } catch (error) {
      console.error('Error stopping screen capture:', error)
    }
  }

  const pauseRecording = () => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach(track => {
        track.enabled = !track.enabled
      })
      setRecordingState(prev => ({ ...prev, isPaused: !prev.isPaused }))
    }
  }

  const fetchRecordings = async () => {
    try {
      const response = await fetch('/api/recordings')
      const data = await response.json()
      setRecordings(data.recordings || [])
    } catch (error) {
      console.error('Failed to fetch recordings:', error)
    }
  }

  const downloadRecording = async (recordingId: string) => {
    try {
      const response = await fetch(`/api/recordings/${recordingId}/download`)
      if (response.ok) {
        const blob = await response.blob()
        const url = window.URL.createObjectURL(blob)
        const a = document.createElement('a')
        a.href = url
        a.download = `recording_${recordingId}.mp4`
        document.body.appendChild(a)
        a.click()
        window.URL.revokeObjectURL(url)
        document.body.removeChild(a)
      } else if (response.status === 409) {
        // Recording is still being processed or corrupted
        const errorData = await response.json()
        alert(`Recording issue: ${errorData.detail || 'Still being processed, please wait a moment and try again.'}`)
        // Refresh the recordings list
        fetchRecordings()
      } else {
        const errorData = await response.json()
        alert(`Download failed: ${errorData.detail || 'Unknown error'}`)
      }
    } catch (error) {
      console.error('Failed to download recording:', error)
      alert('Failed to download recording. Please try again.')
    }
  }

  const formatDuration = (seconds: number) => {
    const mins = Math.floor(seconds / 60)
    const secs = seconds % 60
    return `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`
  }

  useEffect(() => {
    fetchRecordings()
    
    // Cleanup function
    return () => {
      if (streamRef.current) {
        streamRef.current.getTracks().forEach(track => track.stop())
      }
      if (intervalRef.current) {
        clearInterval(intervalRef.current)
      }
      if (pingIntervalRef.current) {
        clearInterval(pingIntervalRef.current)
      }
      if (mediaRecorderRef.current && mediaRecorderRef.current.state === 'recording') {
        mediaRecorderRef.current.stop()
      }
    }
  }, [])

  return (
    <div className="screen-recorder">
      <div className="recorder-controls">
        <div className="status-indicator">
          <div className={`status-dot ${isConnected ? 'connected' : 'disconnected'}`}></div>
          <span>{isConnected ? 'Connected' : 'Disconnected'}</span>
          {recordingState.isRecording && (
            <div className="connection-status">
              <span className={`connection-dot ${connectionStatus}`}></span>
              <span>WebSocket: {connectionStatus}</span>
              <span className="websocket-status" style={{ color: '#4CAF50', fontWeight: 'bold' }}>
                🚀 No Consent Expiration!
              </span>
              {lastPing && (
                <span className="ping-status">
                  📡 {Math.floor((Date.now() - lastPing.getTime()) / 1000)}s ago
                </span>
              )}
            </div>
          )}
        </div>
        
        <div className="recording-info">
          {recordingState.isRecording && (
            <div className="recording-timer">
              <span className="recording-indicator">●</span>
              {formatDuration(recordingState.duration)}
              {recordingState.isPaused && <span className="paused-text"> (Paused)</span>}
            </div>
          )}
        </div>
        
        <div className="control-buttons">
          {!recordingState.isRecording ? (
            <button 
              className="start-btn"
              onClick={startScreenCapture}
              disabled={!isConnected}
            >
              Start Recording (WebSocket)
            </button>
          ) : (
            <div className="recording-controls">
              <button 
                className="pause-btn"
                onClick={pauseRecording}
              >
                {recordingState.isPaused ? 'Resume' : 'Pause'}
              </button>
              <button 
                className="stop-btn"
                onClick={stopScreenCapture}
              >
                Stop Recording
              </button>
            </div>
          )}
        </div>
      </div>
      
      {recordingState.error && (
        <div className="error-message">
          {recordingState.error}
        </div>
      )}
      
      <div className="recordings-section">
        <h3>Recordings</h3>
        <button 
          className="refresh-btn"
          onClick={fetchRecordings}
        >
          Refresh
        </button>
        
        <div className="recordings-list">
          {recordings.length === 0 ? (
            <p>No recordings found</p>
          ) : (
            recordings.map((recording, index) => (
              <div key={recording.recording_id || recording.client_id || index} className="recording-item">
                <div className="recording-info">
                  <span className="recording-id">Recording {index + 1}</span>
                  <span className="recording-status">{recording.status}</span>
                  <span className="recording-time">
                    {new Date(recording.start_time).toLocaleString()}
                  </span>
                </div>
                <div className="recording-actions">
                  {recording.status === 'completed' && (
                    <button 
                      className="download-btn"
                      onClick={() => downloadRecording(recording.recording_id || recording.client_id)}
                    >
                      Download
                    </button>
                  )}
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  )
}

export default WebSocketScreenRecorder
