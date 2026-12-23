# CoachMyData - Build Plan

## ✅ Phase 0: Project Setup (COMPLETE)

- [x] Created project structure at `~/Documents/dev/coachmydata`
- [x] Cloned fresh `garmin-givemydata`
- [x] Created README, .gitignore, docker-compose.yml
- [x] Created backend/frontend directories
- [x] Added requirements.txt

## 🚀 Phase 1: Backend Core (Next - 4-6 hours)

### Database Models (`backend/models.py`)
- [ ] User model (hardcoded for PoC)
- [ ] TrainingPlan model
- [ ] TrainingWorkout model
- [ ] Conversation model
- [ ] Message model
- [ ] PersonalRecord model (cached from Garmin)

### Core Services
- [ ] `backend/database.py` - SQLAlchemy setup
- [ ] `backend/garmin_router.py` - Routes queries to user's Garmin DB
- [ ] `backend/bedrock_client.py` - AWS Bedrock + tool calling
- [ ] `backend/tools.py` - Tool definitions for Bedrock

### API Endpoints (`backend/app.py`)
- [ ] `GET /api/dashboard` - Dashboard data
- [ ] `POST /api/chat` - Chat with AI coach
- [ ] `GET /api/conversations` - Chat history
- [ ] `GET /api/training-plans/:id` - Training plan details
- [ ] `PUT /api/training-plans/:id` - Update plan
- [ ] `GET /api/personal-records` - Cached PRs

## 🎨 Phase 2: Frontend Core (3-4 hours)

### React Setup
- [ ] Initialize Vite + React
- [ ] Port UI prototype to React components
- [ ] Set up routing (if needed)

### Components
- [ ] `Dashboard.jsx` - Main dashboard view
- [ ] `HealthMetrics.jsx` - Today's health card
- [ ] `WeeklyStats.jsx` - Weekly progress card
- [ ] `RecentActivity.jsx` - Recent activity card
- [ ] `TrainingPlanCard.jsx` - Training plan overview
- [ ] `ChatDrawer.jsx` - Sliding chat panel
- [ ] `EditPlanModal.jsx` - Edit plan modal
- [ ] `Header.jsx` - Header with PRs

### API Integration
- [ ] API client setup
- [ ] Dashboard data fetching
- [ ] Chat WebSocket/polling
- [ ] Training plan updates

## 🐳 Phase 3: Docker & Deploy (2-3 hours)

### Docker Setup
- [ ] `backend/Dockerfile`
- [ ] `frontend/Dockerfile`
- [ ] Test locally with docker-compose

### Pi Deployment
- [ ] Copy existing garmin.db to data/garmin/chris/
- [ ] Transfer project to Pi
- [ ] Run on Pi
- [ ] Test end-to-end

## 📋 Your Immediate Action Items

### 1. AWS Credentials (5 minutes)
```bash
# Copy your existing AWS credentials or create new IAM user
cp ~/.aws/credentials ~/Documents/dev/coachmydata/.env

# Or manually create .env:
cd ~/Documents/dev/coachmydata
cp .env.example .env
# Edit .env with your AWS credentials
```

### 2. Copy Existing Garmin Data (1 minute)
```bash
cd ~/Documents/dev/coachmydata
mkdir -p data/garmin/chris
cp ~/Documents/dev/garmin/garmin-givemydata/garmin.db data/garmin/chris/
```

### 3. Initialize Git (Optional - 2 minutes)
```bash
cd ~/Documents/dev/coachmydata
git init
git add .
git commit -m "Initial project setup"

# Create GitHub repo and push (optional)
# gh repo create coachmydata --private
# git remote add origin <url>
# git push -u origin main
```

## 🔨 Build Order

### Session 1: Backend Foundation (Today)
**Time: 2-3 hours**
1. Set up virtual environment
2. Create database models
3. Initialize SQLite database
4. Test Garmin data access via garmin_mcp

### Session 2: Backend API (Today/Tomorrow)
**Time: 2-3 hours**
1. Create Flask app structure
2. Implement dashboard endpoint
3. Test with real Garmin data
4. Implement Bedrock client

### Session 3: Chat Integration (Tomorrow)
**Time: 2-3 hours**
1. Tool definitions
2. Tool execution logic
3. Chat endpoint with tool calling loop
4. Test conversation flow

### Session 4: Frontend (Tomorrow)
**Time: 3-4 hours**
1. Initialize React app
2. Port UI components from prototype
3. Connect to backend API
4. Test full flow

### Session 5: Docker & Deploy (Day 3)
**Time: 2-3 hours**
1. Create Dockerfiles
2. Test locally
3. Deploy to Pi
4. End-to-end testing

## Success Criteria

### PoC Complete When:
- ✅ Dashboard shows real Garmin data (PRs, weekly stats, today's health)
- ✅ Training plan displays with current week
- ✅ Chat drawer opens and can send messages
- ✅ AI responds using Bedrock with tool calls
- ✅ Can ask "What's my heart rate today?" and get real data
- ✅ AI can update training plan
- ✅ Runs on Pi via Docker
- ✅ Accessible from the LAN on port 3000

## Next Steps

**Right now:**
1. Copy your AWS credentials to `.env`
2. Copy garmin.db to `data/garmin/chris/`
3. Tell me when ready, and I'll start building the backend!

**After PoC works:**
- Phase 2: Add Google OAuth
- Phase 3: Multi-user support
- Phase 4: PostgreSQL integration
- Phase 5: Grafana embedding
