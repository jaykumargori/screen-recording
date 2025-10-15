import { useState } from 'react'
import ScreenRecorder from './components/ScreenRecorder'
import WebSocketScreenRecorder from './components/WebSocketScreenRecorder'
import './App.css'

function App() {
  const [recorderType, setRecorderType] = useState<'webrtc' | 'websocket'>('websocket')

  return (
    <div className="App">
      <header className="App-header">
        <h1>Screen Recording App</h1>
        <p>Choose your recording method:</p>
        <div className="recorder-selector">
          <button 
            className={recorderType === 'websocket' ? 'active' : ''}
            onClick={() => setRecorderType('websocket')}
          >
            🚀 WebSocket (3G Optimized)
          </button>
          <button 
            className={recorderType === 'webrtc' ? 'active' : ''}
            onClick={() => setRecorderType('webrtc')}
          >
            🌐 WebRTC (Advanced)
          </button>
        </div>
        <div className="recorder-info">
          {recorderType === 'websocket' ? (
            <p>✅ No "Consent to send expired" issues • Works on 3G • Simple & Reliable</p>
          ) : (
            <p>⚠️ May have consent expiration on 3G • Advanced features • TURN servers required</p>
          )}
        </div>
      </header>
      <main>
        {recorderType === 'websocket' ? (
          <WebSocketScreenRecorder />
        ) : (
          <ScreenRecorder />
        )}
      </main>
    </div>
  )
}

export default App