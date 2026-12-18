"""Tk strategy entry point; legacy imports remain available here."""
import math
import random
import tkinter as tk
from collections import deque
from tkinter import messagebox
from strategy.settings import *
from strategy.model import BoardModel, GameState, Faction
from strategy.rules import Action, ActionResult, CombatForecast, Rules, calculate_combat
from strategy.camera import Camera
from strategy.rendering import WorldRaster, MapRenderer
from strategy.ai import iter_ai_plan, plan_ai_actions
from strategy.ui import StrategyGame, play_sound, main

if __name__ == "__main__":
    main()
