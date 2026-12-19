# KAIZEN AI

KAIZEN is a local personal AI assistant with FastAPI, Ollama, React, Supabase persistence, RAG document search, memory, feedback, and permissioned Windows actions.

## Run KAIZEN

1. Start Ollama.
2. Install the required models:

   ```powershell
   ollama pull qwen3:1.7b
   ollama pull nomic-embed-text
   ```

3. Create `.env` in the project root if needed:

   ```text
   SUPABASE_URL=your_supabase_project_url
   SUPABASE_KEY=your_supabase_anon_or_service_key
   OLLAMA_BASE_URL=http://127.0.0.1:11434
   AI_MODEL=qwen3:1.7b
   EMBEDDING_MODEL=nomic-embed-text
   KAIZEN_API_KEY=
   ```

4. Start the backend:

   ```powershell
   .\venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8001
   ```

5. Start the frontend:

   ```powershell
   cd kaizen-frontend
   npm run dev
   ```

Open `http://localhost:5173`.

## Supabase migration

The migration in `migrations/001_kaizen_complete_schema.sql` is non-destructive and preserves existing tables and rows.

1. Open the Supabase project SQL Editor.
2. Paste the complete migration file.
3. Run it once.
4. Restart KAIZEN.
5. Check `GET /health` and `GET /rag/status`.

Until the migration is applied, KAIZEN automatically uses local in-process fallback storage. Restarting the backend clears those fallback records. Supabase credentials or database connection credentials are not automatically applied by the application.

## Tests

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -v
cd kaizen-frontend
npm run build
npm run lint
```

## Safety

Opening an application or performing a modifying action always requires an explicit pending-action approval. Workspace reads are limited to the KAIZEN workspace, sensitive files are blocked, and actions are audited.

## Voice controls

- MIC ON starts browser speech recognition and MIC OFF stops it immediately.
- KAIZEN VOICE ON speaks final responses; KAIZEN VOICE OFF keeps text-only output.
- Push-to-talk and continuous-conversation controls are optional.
- Stop speaking and emergency STOP are available in the voice control bar.
- Browser speech recognition and speech synthesis require microphone/speech support in Chromium or a compatible browser.

## Research

KAIZEN performs automatic web research for clearly current or time-sensitive questions. Search results and retrieved page excerpts are cached briefly. Source links are displayed in the chat response. If the internet is unavailable, KAIZEN reports the search failure rather than claiming a live search occurred.
