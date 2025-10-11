# Quick Start Guide

## 🚀 Getting Started

### Option 1: Using the startup script (Recommended)

1. **Start the Backend:**
   ```bash
   python start_backend.py
   ```

2. **Start the Frontend:**
   ```bash
   cd frontend
   npm run dev
   ```

### Option 2: Manual startup

1. **Backend:**
   ```bash
   pip install -r requirements.txt
   python main.py
   ```

2. **Frontend:**
   ```bash
   cd frontend
   npm install
   npm run dev
   ```

## 🌐 Access Points

- **Frontend**: http://localhost:5173
- **Backend API**: http://localhost:8000
- **API Documentation**: http://localhost:8000/docs

## 🎥 How to Use

1. Open http://localhost:5173 in your browser
2. Click "Start Recording"
3. Select the screen/window to record
4. Use pause/resume as needed
5. Click "Stop Recording" when done
6. Download your MP4 recording

## 🔧 Troubleshooting

- Make sure both servers are running
- Check browser console for errors
- Ensure screen recording permissions are granted
- Try refreshing the page if connection fails

## 📝 Notes

- Recordings are saved in the `recordings/` directory
- The app supports Chrome, Firefox, Safari, and Edge
- WebRTC requires HTTPS in production
