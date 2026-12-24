#!/bin/bash
cd ~/careguard_hub
source venv/bin/activate
python ble_worker.py &
BLE_PID=$!
trap "kill $BLE_PID 2>/dev/null" EXIT
streamlit run app.py --server.address 0.0.0.0 --server.port 8501
