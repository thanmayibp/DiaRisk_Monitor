# DiaRisk Monitor v4 — Enhanced

## What's New in v4

### ✅ Complete Feature Enhancements

1. **Graphical Visualization (Diabetic Dashboard)**
   - Bar charts for Blood Glucose (FBS, PPBS, RBS) with color-coded status
   - Interactive tab switching between Glucose, Vitals, and Symptoms graphs
   - Vitals indicator cards with normal/borderline/danger color coding
   - Horizontal bar charts for symptom presence indicators
   - Uses Chart.js — all client-side, no extra backend

2. **Maintain Streak Dashboard** (`/streak`)
   - Completely separate from the risk dashboard
   - Daily check-in: sleep, activity, diet adherence, mood, glucose check
   - Current streak + best streak + weekly consistency %
   - 7-day calendar visualization
   - Persistent streak data (JSON file)

3. **Gamification — Health Challenges** (`/challenges`)
   - 7-Day Sugar Reset Challenge
   - 10K Steps for Stable Glucose Challenge
   - 5-Day Sleep Fix Challenge
   - All optional, no penalties, progress tracking

4. **AI-Based Early Risk Estimation (Pre-Lab)**
   - Only for non-diagnosed users (No flow)
   - Based on: age, BMI, family history, sleep, activity, diet
   - Labeled clearly: "AI-assisted early risk estimation for awareness only"
   - No numerical diagnosis, no disease confirmation

5. **Personalized Micro-Actions**
   - Condition-based: poor sleep → evening walk suggestion
   - BMI high → calorie awareness micro-goal
   - Low activity → 5-minute movement reminder  
   - High risk → nearby screening center recommendation
   - Streak broken → gentle motivational message

6. **Enhanced Report**
   - Includes streak count
   - AI estimation section
   - Professional consultation recommendation based on risk level
   - Clean print/PDF layout

7. **Accessibility-First UI**
   - Sora + Playfair Display fonts (readable, accessible)
   - Large touch targets for all interactive elements
   - Simple language throughout
   - Mobile-responsive grid layouts

## Running the App

```bash
pip install flask
python app.py
# Opens at http://localhost:5050
```

## Core Principles (Maintained)
- NOT a medical device
- Does NOT diagnose or prescribe
- All risk score calculations happen only in backend
- Frontend displays results, trends, and guidance only
- Ethical safety layer on every major screen
- Clear disclaimers everywhere
