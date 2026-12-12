# Milestone 1 wheel prototype
From the project root with the existing virtual environment activated:

    python -m pytest
    python -m prototypes.milestone_01.wheel_demo

The demo opens localhost:5007. Try 2, 5, 10, 20 and 30 student sectors, random and predetermined outcomes, and all three wheels at 15/30/60 FPS. Verify pointer alignment, label readability, deceleration, and control re-enabling. FPS is a requested callback rate, not a measured browser rendering rate. The three wheels are independent; mode-dependent QB selection belongs to M2. No database or app.py changes are needed. Browser rendering and Panel startup require local validation.
