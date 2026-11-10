# ViQA web

Yêu cầu Node.js 24 trở lên.

```powershell
npm ci
npm run dev
```

Máy chủ API mặc định chạy ở `http://127.0.0.1:8000`; Vite chuyển tiếp mọi đường dẫn `/api`, gồm luồng SSE.

Chạy toàn bộ ở chế độ giả lập, không gọi LLM thật:

```powershell
cd ..
.\.venv\Scripts\python.exe -m viqa.api --fake-llm
cd web
npm run dev
```

Kiểm tra và build:

```powershell
npm run lint
npm run typecheck
npm test -- --run
npm run build
```

Trên Windows, chạy Vitest từ đường dẫn có chữ ổ đĩa viết hoa `D:\…`. Đường dẫn chữ thường `d:/…` có thể làm `setup.ts` báo lỗi `failed to find the current suite`.
