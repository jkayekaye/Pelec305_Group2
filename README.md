# 🚀 PELEC305 | Group 2 Project

Welcome to the **PELEC305 Group 2** repository. This project consists of a Python backend server and a dedicated frontend interface.

## 📋 Prerequisites

Before starting, make sure you have the following installed:

- Python 3.10 or higher (make sure **Add Python to PATH** is checked during installation)
- Git
- A code editor such as VS Code or PyCharm

---

## 🛠️ Installation and Setup

### 1. Clone the Repository

```bash
git clone https://github.com/jkayekaye/Pelec305_Group2.git
cd Pelec305_Group2
```

### 2. Project Structure

```plaintext
Pelec305_Group2/
├── PELEC/       # Core project modules
├── backend/     # Server-side logic and APIs
└── frontend/    # Client-side user interface
```

### 3. Backend Setup and Run

Navigate to the backend folder:

```bash
cd backend
```

Create a virtual environment:

**Windows**
```bash
python -m venv venv
```

**macOS/Linux**
```bash
python3 -m venv venv
```

Activate the virtual environment:

**Windows (Command Prompt)**
```bash
venv\Scripts\activate
```

**Windows (PowerShell)**
```bash
.\venv\Scripts\activate
```

**macOS/Linux**
```bash
source venv/bin/activate
```

Install the required packages:

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

Run the backend server:

```bash
python main.py
```

### 4. Frontend Setup and Run

Open a new terminal and navigate to the frontend folder:

```bash
cd Pelec305_Group2/frontend
```

Install frontend dependencies:

```bash
pip install -r requirements.txt
```

If the frontend uses Streamlit:

```bash
streamlit run app.py
```

If the frontend runs as a standard Python application:

```bash
python main.py
```

---

## 💡 Troubleshooting

### Port Already in Use

If you receive an error such as:

```bash
Address already in use
```

Make sure that the required ports (e.g., 5000, 8000, or 8501) are not being used by another application.

### Environment Variables

If the project requires API keys, database credentials, or other environment variables, create a `.env` file inside the `backend/` directory and add the required values according to the project configuration.

### Deactivate the Virtual Environment

When you are finished working on the project, you can deactivate the virtual environment:

```bash
deactivate
```

---

## ✅ Running the Complete Application

1. Start the backend server:

```bash
cd backend
venv\Scripts\activate
python main.py
```

2. Open a new terminal and start the frontend:

```bash
cd frontend
pip install -r requirements.txt
streamlit run app.py
```

3. Open the URL provided by Streamlit in your browser and begin using the application.
