import React, { useState, useRef, useCallback, useEffect } from 'react'
import './ScreenRecorder.css'

interface RecordingState {
  isRecording: boolean
  isPaused: boolean
  duration: number
  error: string | null
}

const ScreenRecorder: React.FC = () => {
  const [recordingState, setRecordingState] = useState<RecordingState>({
    isRecording: false,
    isPaused: false,
    duration: 0,
    error: null
  })
  
  const [recordings, setRecordings] = useState<any[]>([])
  const [isConnected, setIsConnected] = useState(false)
  const [connectionStatus, setConnectionStatus] = useState<string>('disconnected')
  const [lastHeartbeat, setLastHeartbeat] = useState<Date | null>(null)
  const [turnRelayActive, setTurnRelayActive] = useState<boolean>(false)
  
  const wsRef = useRef<WebSocket | null>(null)
  const peerConnectionRef = useRef<RTCPeerConnection | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const clientId = useRef<string>(`client_${Date.now()}`)
  
  // Generate new client ID for each recording session
  const generateNewClientId = () => {
    clientId.current = `client_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`
    return clientId.current
  }

  // Initialize WebSocket connection
  useEffect(() => {
    const connectWebSocket = () => {
      try {
        wsRef.current = new WebSocket(`ws://localhost:8000/ws/${clientId.current}`)
        
        wsRef.current.onopen = () => {
          console.log('WebSocket connected')
          setIsConnected(true)
        }
        
        wsRef.current.onmessage = (event) => {
          const message = JSON.parse(event.data)
          handleWebSocketMessage(message)
        }
        
        wsRef.current.onclose = () => {
          console.log('WebSocket disconnected')
          setIsConnected(false)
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
      case 'answer':
        if (peerConnectionRef.current) {
          await peerConnectionRef.current.setRemoteDescription(new RTCSessionDescription(message))
        }
        break
      case 'ice-candidate':
        if (peerConnectionRef.current) {
          await peerConnectionRef.current.addIceCandidate(new RTCIceCandidate(message.candidate))
        }
        break
      case 'recording-stopped':
        console.log('Recording stopped by backend')
        setRecordingState(prev => ({ ...prev, isRecording: false, isPaused: false }))
        if (intervalRef.current) {
          clearInterval(intervalRef.current)
          intervalRef.current = null
        }
        // Clean up local resources
        if (streamRef.current) {
          streamRef.current.getTracks().forEach(track => track.stop())
          streamRef.current = null
        }
        if (peerConnectionRef.current) {
          // Clear health check interval if it exists
          if ((peerConnectionRef.current as any).healthCheckInterval) {
            clearInterval((peerConnectionRef.current as any).healthCheckInterval)
          }
          peerConnectionRef.current.close()
          peerConnectionRef.current = null
        }
        fetchRecordings()
        break
      case 'heartbeat':
        // Respond to heartbeat to keep connection alive
        setLastHeartbeat(new Date())
        if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
          wsRef.current.send(JSON.stringify({
            type: 'heartbeat-ack',
            client_id: message.client_id,
            timestamp: new Date().toISOString()
          }))
        }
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
      
      // Clean up any existing peer connection
      if (peerConnectionRef.current) {
        // Clear all keep-alive intervals
        if ((peerConnectionRef.current as any).healthCheckInterval) {
          clearInterval((peerConnectionRef.current as any).healthCheckInterval)
        }
        if ((peerConnectionRef.current as any).iceRestartInterval) {
          clearInterval((peerConnectionRef.current as any).iceRestartInterval)
        }
        if ((peerConnectionRef.current as any).continuousDataFlowInterval) {
          clearInterval((peerConnectionRef.current as any).continuousDataFlowInterval)
        }
        if ((peerConnectionRef.current as any)._ultraKeepAliveInterval) {
          clearInterval((peerConnectionRef.current as any)._ultraKeepAliveInterval)
        }
        if ((peerConnectionRef.current as any)._aggressiveKeepAliveInterval) {
          clearInterval((peerConnectionRef.current as any)._aggressiveKeepAliveInterval)
        }
        if ((peerConnectionRef.current as any)._keepAliveInterval) {
          clearInterval((peerConnectionRef.current as any)._keepAliveInterval)
        }
        peerConnectionRef.current.close()
        peerConnectionRef.current = null
      }
      
      // Clear any existing timer
      if (intervalRef.current) {
        clearInterval(intervalRef.current)
        intervalRef.current = null
      }
      
      // Generate new client ID for this recording session
      const newClientId = generateNewClientId()
      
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
      
      // Create peer connection with ULTRA-ROBUST 3G configuration
      const peerConnection = new RTCPeerConnection({
        iceServers: [
          // Multiple STUN servers for initial connectivity
          { urls: 'stun:stun.l.google.com:19302' },
          { urls: 'stun:stun1.l.google.com:19302' },
          { urls: 'stun:stun2.l.google.com:19302' },
          { urls: 'stun:stun3.l.google.com:19302' },
          { urls: 'stun:stun4.l.google.com:19302' },
          
          // Primary TURN servers (Metered.ca - Free)
          {
            urls: [
              'turn:a.relay.metered.ca:80',
              'turn:a.relay.metered.ca:80?transport=tcp',
              'turn:a.relay.metered.ca:443',
              'turns:a.relay.metered.ca:443'
            ],
            username: 'openrelayproject',
            credential: 'openrelayproject'
          },
          
          // Backup TURN servers
          {
            urls: [
              'turn:b.relay.metered.ca:80',
              'turn:b.relay.metered.ca:80?transport=tcp',
            ],
            username: 'openrelayproject',
            credential: 'openrelayproject'
          },
          
          // Additional TURN servers for maximum reliability
          {
            urls: [
              'turn:openrelay.metered.ca:80',
              'turn:openrelay.metered.ca:80?transport=tcp',
            ],
            username: 'openrelayproject',
            credential: 'openrelayproject'
          }
        ]
        // Note: iceTransportPolicy removed to allow both direct and relay connections
      })
      
      peerConnectionRef.current = peerConnection
      
      // Add tracks to peer connection
      stream.getTracks().forEach(track => {
        peerConnection.addTrack(track, stream)
      })
      
      // Handle ICE candidates
      peerConnection.onicecandidate = (event) => {
        if (event.candidate && wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
          // Log if it's a relay candidate (TURN)
          if (event.candidate.candidate.includes('relay')) {
            console.log('✅ TURN relay candidate generated - this will help with 3G connectivity')
            setTurnRelayActive(true)
          }
          
          wsRef.current.send(JSON.stringify({
            type: 'ice-candidate',
            candidate: event.candidate,
            client_id: newClientId
          }))
        } else if (!event.candidate) {
          console.log('ICE gathering complete')
        }
      }
      
      // Monitor connection state
      peerConnection.onconnectionstatechange = () => {
        console.log('Connection state:', peerConnection.connectionState)
        setConnectionStatus(peerConnection.connectionState)
        
        if (peerConnection.connectionState === 'connected') {
          // Start recording timer when connection is established
          if (!recordingState.isRecording) {
            setRecordingState(prev => ({ ...prev, isRecording: true, duration: 0, error: null }))
            intervalRef.current = setInterval(() => {
              setRecordingState(prev => ({ ...prev, duration: prev.duration + 1 }))
            }, 1000)
          }
        } else if (peerConnection.connectionState === 'failed') {
          setRecordingState(prev => ({ ...prev, error: 'Connection failed' }))
        } else if (peerConnection.connectionState === 'disconnected') {
          setRecordingState(prev => ({ ...prev, error: 'Connection disconnected' }))
        }
      }
      
      // Monitor ICE connection state to see if TURN is being used
      peerConnection.oniceconnectionstatechange = () => {
        console.log('ICE connection state:', peerConnection.iceConnectionState)
        if (peerConnection.iceConnectionState === 'connected') {
          console.log('✅ ICE connected - TURN relay should be working')
        } else if (peerConnection.iceConnectionState === 'failed') {
          console.log('❌ ICE connection failed - TURN relay may not be available')
          setRecordingState(prev => ({ ...prev, error: 'ICE connection failed' }))
          // Try to reconnect or stop recording
          setTimeout(() => {
            if (peerConnection.iceConnectionState === 'failed') {
              stopScreenCapture()
            }
          }, 5000)
        } else if (peerConnection.iceConnectionState === 'disconnected') {
          console.log('ICE connection disconnected, attempting to reconnect...')
          // The connection might recover, so we don't immediately stop
        } else if (peerConnection.iceConnectionState === 'checking') {
          console.log('🔄 ICE checking - gathering candidates...')
        } else if (peerConnection.iceConnectionState === 'completed') {
          console.log('✅ ICE gathering completed')
        }
      }
      
      // Monitor ICE gathering state
      peerConnection.onicegatheringstatechange = () => {
        console.log('ICE gathering state:', peerConnection.iceGatheringState)
        if (peerConnection.iceGatheringState === 'complete') {
          console.log('✅ ICE gathering complete')
        }
      }
      
      
      
      // Create ULTRA-AGGRESSIVE data channel for 3G keep-alive
      let dataChannel: RTCDataChannel | null = null
      try {
        dataChannel = peerConnection.createDataChannel('ultra_keepalive', {
          ordered: false,
          maxRetransmits: 0
        })
        console.log('Created ULTRA-AGGRESSIVE data channel for 3G keep-alive')
        
        dataChannel.onopen = () => {
          console.log('Data channel opened - starting ULTRA-AGGRESSIVE keep-alive')
          
          // ULTRA-AGGRESSIVE keep-alive for 3G networks
          const ultraKeepAliveInterval = setInterval(() => {
            if (dataChannel && dataChannel.readyState === 'open') {
              const timestamp = Date.now()
              dataChannel.send(`ultra_k${timestamp}`)
              dataChannel.send(`ping_${timestamp}`)
              dataChannel.send(`heartbeat_${timestamp}`)
              dataChannel.send(`consent_renewal_${timestamp}`)
            } else {
              clearInterval(ultraKeepAliveInterval)
            }
          }, 25) // Send every 25ms for 3G reliability
          
          // Additional aggressive keep-alive
          const aggressiveKeepAliveInterval = setInterval(() => {
            if (dataChannel && dataChannel.readyState === 'open') {
              const timestamp = Date.now()
              dataChannel.send(`aggressive_${timestamp}`)
              dataChannel.send(`keepalive_${timestamp}`)
              dataChannel.send(`ice_keepalive_${timestamp}`)
            } else {
              clearInterval(aggressiveKeepAliveInterval)
            }
          }, 50) // Send every 50ms
          
          // Store intervals for cleanup
          ;(peerConnection as any)._ultraKeepAliveInterval = ultraKeepAliveInterval
          ;(peerConnection as any)._aggressiveKeepAliveInterval = aggressiveKeepAliveInterval
        }
        
        dataChannel.onerror = (error) => {
          console.log('Data channel error:', error)
        }
        
      } catch (error) {
        console.log('Failed to create data channel:', error)
      }
      
      // Handle data channel for keepalive
      peerConnection.ondatachannel = (event) => {
        const channel = event.channel
        console.log('Data channel received:', channel.label)
        
        channel.onopen = () => {
          console.log('Data channel opened:', channel.label)
        }
        
        channel.onmessage = (event) => {
          console.log('Data channel message:', event.data)
          // Respond to keepalive messages
          if (event.data.startsWith('keepalive-')) {
            channel.send(`keepalive-ack-${event.data.split('-')[1]}`)
          }
        }
      }
      
      // Create and send offer
      const offer = await peerConnection.createOffer()
      await peerConnection.setLocalDescription(offer)
      
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({
          type: 'offer',
          sdp: offer.sdp,
          client_id: newClientId
        }))
      }
      
      // Wait for connection to be established before starting timer
      const waitForConnection = () => {
        return new Promise<void>((resolve) => {
          const checkConnection = () => {
            if (peerConnection.connectionState === 'connected') {
              resolve()
            } else if (peerConnection.connectionState === 'connecting') {
              setTimeout(checkConnection, 100)
            } else {
              resolve() // Resolve anyway after timeout
            }
          }
          checkConnection()
        })
      }
      
      // Wait for connection and then start recording timer
      waitForConnection().then(() => {
        // Only start the timer when WebRTC connection is established
        if (peerConnection.connectionState === 'connected') {
          setRecordingState(prev => ({ ...prev, isRecording: true, duration: 0, error: null }))
          intervalRef.current = setInterval(() => {
            setRecordingState(prev => ({ ...prev, duration: prev.duration + 1 }))
          }, 1000)
        }
        
        // Add periodic connection health check with 3G optimization
        const healthCheckInterval = setInterval(() => {
          if (peerConnection && peerConnection.connectionState === 'failed') {
            console.log('Connection failed, stopping recording...')
            stopScreenCapture()
            clearInterval(healthCheckInterval)
          } else if (peerConnection && peerConnection.connectionState === 'disconnected') {
            console.log('Connection disconnected, attempting ICE restart...')
            // Try ICE restart immediately
            try {
              peerConnection.createOffer().then(offer => {
                peerConnection.setLocalDescription(offer)
                console.log('ICE restart initiated from frontend')
              })
            } catch (error) {
              console.error('ICE restart failed:', error)
            }
            
            // Give it 5 seconds to recover
            setTimeout(() => {
              if (peerConnection && peerConnection.connectionState === 'disconnected') {
                console.log('Connection did not recover, stopping recording...')
                stopScreenCapture()
                clearInterval(healthCheckInterval)
              }
            }, 5000)
          }
        }, is3G ? 1000 : 3000) // Check every 1 second for 3G, 3 seconds for others
        
        // Store the health check interval for cleanup
        ;(peerConnection as any).healthCheckInterval = healthCheckInterval
        
        // Proactive ICE restart for 3G networks
        const iceRestartInterval = setInterval(() => {
          if (peerConnection && peerConnection.connectionState === 'connected') {
            try {
              peerConnection.createOffer().then(offer => {
                peerConnection.setLocalDescription(offer)
                console.log('Proactive ICE restart for 3G reliability')
              })
            } catch (error) {
              console.error('Proactive ICE restart failed:', error)
            }
          }
        }, is3G ? 3000 : 10000) // Every 3 seconds for 3G, 10 seconds for others
        
        // Store the ICE restart interval for cleanup
        ;(peerConnection as any).iceRestartInterval = iceRestartInterval
        
        // Continuous data flow for 3G networks
        const continuousDataFlowInterval = setInterval(() => {
          if (dataChannel && dataChannel.readyState === 'open') {
            const timestamp = Date.now()
            // Send burst of messages every 200ms
            for (let i = 0; i < 5; i++) {
              dataChannel.send(`continuous_${timestamp}_${i}`)
              dataChannel.send(`flow_${timestamp}_${i}`)
              dataChannel.send(`consent_${timestamp}_${i}`)
            }
          }
        }, is3G ? 200 : 500) // Every 200ms for 3G, 500ms for others
        
        // Store the continuous data flow interval for cleanup
        ;(peerConnection as any).continuousDataFlowInterval = continuousDataFlowInterval
      })
      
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
      // Send stop signal to backend first
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({
          type: 'stop-recording',
          client_id: clientId.current
        }))
      }
      
      // Wait a moment for backend to process the stop signal
      await new Promise(resolve => setTimeout(resolve, 2000))
      
      // Stop local stream
      if (streamRef.current) {
        streamRef.current.getTracks().forEach(track => track.stop())
        streamRef.current = null
      }
      
      // Close peer connection
      if (peerConnectionRef.current) {
        // Clear all intervals
        if ((peerConnectionRef.current as any).healthCheckInterval) {
          clearInterval((peerConnectionRef.current as any).healthCheckInterval)
        }
        if ((peerConnectionRef.current as any).iceRestartInterval) {
          clearInterval((peerConnectionRef.current as any).iceRestartInterval)
        }
        if ((peerConnectionRef.current as any).continuousDataFlowInterval) {
          clearInterval((peerConnectionRef.current as any).continuousDataFlowInterval)
        }
        if ((peerConnectionRef.current as any)._ultraKeepAliveInterval) {
          clearInterval((peerConnectionRef.current as any)._ultraKeepAliveInterval)
        }
        if ((peerConnectionRef.current as any)._aggressiveKeepAliveInterval) {
          clearInterval((peerConnectionRef.current as any)._aggressiveKeepAliveInterval)
        }
        if ((peerConnectionRef.current as any)._keepAliveInterval) {
          clearInterval((peerConnectionRef.current as any)._keepAliveInterval)
        }
        peerConnectionRef.current.close()
        peerConnectionRef.current = null
      }
      
      // Clear timer
      if (intervalRef.current) {
        clearInterval(intervalRef.current)
        intervalRef.current = null
      }
      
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
        // Recording is still being processed
        alert('Recording is still being processed, please wait a moment and try again.')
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
      if (peerConnectionRef.current) {
        peerConnectionRef.current.close()
      }
      if (intervalRef.current) {
        clearInterval(intervalRef.current)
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
              <span>WebRTC: {connectionStatus}</span>
              {turnRelayActive && (
                <span className="turn-relay-status" style={{ color: '#4CAF50', fontWeight: 'bold' }}>
                  🔄 TURN Relay Active
                </span>
              )}
              {lastHeartbeat && (
                <span className="heartbeat-status">
                  ♥ {Math.floor((Date.now() - lastHeartbeat.getTime()) / 1000)}s ago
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
              Start Recording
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

export default ScreenRecorder
