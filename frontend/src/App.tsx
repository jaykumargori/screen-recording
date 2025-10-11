import React from 'react'
import ScreenRecorder from './components/ScreenRecorder'
import './App.css'

function App() {
  return (
    <div className="App">
      <header className="App-header">
        <h1>Screen Recording App</h1>
        <p>AI-powered screen recording with WebRTC</p>
      </header>
      <main>
        <ScreenRecorder />
      </main>
    </div>
  )
}

export default App