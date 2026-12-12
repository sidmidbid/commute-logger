from fastapi import FastAPI

app = FastAPI(title="Commute Logger API")


@app.get("/")
def health_check():
    return {"status": "ok", "message": "Commute Logger is running!"}