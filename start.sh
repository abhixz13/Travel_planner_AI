#!/bin/bash
# Start the FastAPI backend on port 8000
uvicorn api_server:app --host 0.0.0.0 --port 8000 &
BACKEND_PID=$!

# Wait for backend to be ready
echo "Waiting for backend to start..."
for i in $(seq 1 20); do
  if curl -s http://localhost:8000/health > /dev/null 2>&1; then
    echo "Backend ready."
    break
  fi
  sleep 1
done

# Start the Vite frontend on port 5000
cd frontend && npm run dev
