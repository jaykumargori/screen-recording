# Screen Recording App with WebRTC

An optimized screen recording application built with FastAPI backend and React.js frontend, using aiortc WebRTC technology for real-time screen capture and MP4 recording.

## Features

- 🎥 Real-time screen recording using WebRTC
- 🚀 Optimized performance with aiortc
- 📱 Modern React.js frontend with TypeScript
- 🔄 WebSocket-based signaling
- 💾 MP4 video output
- ⏸️ Pause/Resume functionality
- 📥 Download recordings
- 🎨 Beautiful, responsive UI

## Architecture

- **Backend**: FastAPI with aiortc WebRTC
- **Frontend**: React.js with TypeScript and Vite
- **Communication**: WebSocket for signaling, WebRTC for media
- **Recording**: Real-time MP4 encoding using av library

## Prerequisites

- Python 3.8+
- Node.js 16+
- npm or yarn

## Installation

### Backend Setup

1. Install Python dependencies:
```bash
pip install -r requirements.txt
```

2. Start the FastAPI server:
```bash
python main.py
```

The backend will be available at `http://localhost:8000`

### Frontend Setup

1. Navigate to the frontend directory:
```bash
cd frontend
```

2. Install dependencies:
```bash
npm install
```

3. Start the development server:
```bash
npm run dev
```

The frontend will be available at `http://localhost:5173`

## Usage

1. Open your browser and navigate to `http://localhost:5173`
2. Click "Start Recording" to begin screen capture
3. Select the screen or application window you want to record
4. Use "Pause" to pause/resume recording
5. Click "Stop Recording" to finish and save the recording
6. Download your recordings from the recordings list

## API Endpoints

### WebSocket
- `ws://localhost:8000/ws/{client_id}` - WebRTC signaling

### REST API
- `GET /` - API status
- `GET /recordings` - List all recordings
- `GET /recordings/{recording_id}/download` - Download specific recording
- `DELETE /recordings/{recording_id}` - Delete specific recording

## Technical Details

### WebRTC Implementation
- Uses aiortc for WebRTC peer connections
- Real-time video stream processing
- Optimized frame handling for performance

### Recording Process
1. Frontend captures screen using `getDisplayMedia()`
2. Video stream is sent via WebRTC to backend
3. Backend processes stream and records to MP4
4. Real-time encoding using av library

### Performance Optimizations
- Frame rate control (30 FPS default)
- Efficient video encoding
- WebSocket connection management
- Memory optimization for long recordings

## Browser Compatibility

- Chrome 72+
- Firefox 66+
- Safari 13+
- Edge 79+

## Development

### Backend Development
```bash
# Run with auto-reload
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

### Frontend Development
```bash
cd frontend
npm run dev
```

## Troubleshooting

### Common Issues

1. **WebSocket Connection Failed**
   - Ensure backend is running on port 8000
   - Check firewall settings

2. **Screen Capture Permission Denied**
   - Grant screen recording permissions in browser
   - Try refreshing the page

3. **Recording Not Starting**
   - Check browser console for errors
   - Ensure WebRTC is supported

### Performance Tips

- Close unnecessary applications during recording
- Use a stable internet connection
- Monitor system resources during long recordings

## License

MIT License - feel free to use this project for your own applications.

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Submit a pull request

## Support

For issues and questions, please open an issue on GitHub.
