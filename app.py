import streamlit as st
import google.generativeai as genai
import time
import ast
import json
from datetime import datetime, timedelta
# FIX: Import get_user_details from users.py
from users import check_login, create_user_page, get_mongo_client, register_user, login_user, get_user_details

# Import agentic intelligence features
try:
    from agentic_intelligence import get_quick_insight, get_proactive_notification, process_conversational_input, save_user_preferences, get_user_preferences, FoodAgent
    AGENTIC_FEATURES_AVAILABLE = True
except ImportError:
    AGENTIC_FEATURES_AVAILABLE = False

# Import fitness agent features
try:
    from fitness_agent import get_fitness_insight, get_activity_recommendation, get_calorie_based_meal_suggestion, calculate_bmi, calculate_daily_calories, save_fitness_goals, get_fitness_goals, save_fitness_meal_rating, get_fitness_meal_insights, generate_gemini_fitness_suggestions, analyze_activity_data
    FITNESS_AGENT_AVAILABLE = True
except ImportError:
    FITNESS_AGENT_AVAILABLE = False

# ======================================================================================
# API Configuration and Database Setup
# ======================================================================================

# Configure the Gemini API. The key is retrieved from Streamlit's secrets.
try:
    genai.configure(api_key=st.secrets["GEMINI_API_KEY"])
except KeyError:
    st.error("Gemini API key not found. Please add 'GEMINI_API_KEY' to your `.streamlit/secrets.toml` file.")
    st.stop()

def save_to_db(data):
    """Saves a single food choice to the MongoDB database."""
    client = get_mongo_client()
    db = client["food_agent_db"]
    collection = db["food_choices"]
    collection.insert_one(data)

def fetch_history_from_db(user_id):
    """Fetches all food choices for a specific user from the database."""
    client = get_mongo_client()
    db = client["food_agent_db"]
    collection = db["food_choices"]
    return list(collection.find({"user_id": user_id}).sort("timestamp", -1))

def get_all_learner_users():
    """Retrieves all registered users from the database."""
    client = get_mongo_client()
    db = client["food_agent_db"]
    users_collection = db["users"]
    # We assume all registered users are 'Learners' in this context.
    return [user['username'] for user in users_collection.find({})]

# ======================================================================================
# Predefined Food Choices & Categories
# ======================================================================================

# User-defined eating occasions/categories
# This is the master list of all possible categories
MASTER_CATEGORIES = [
    "Daily choices",
    "Protein is calling",
    "Period is killing",
    "Desserts",
    "Cheat meals",
    "Exams",
    "Favourites"
]

# Function to filter categories based on user status (FIX for new users)
def get_user_categories(user_id):
    """Dynamically determines the list of categories available for the target user."""
    
    # 1. Get user details
    user_details = get_user_details(user_id)
    gender = user_details.get('gender', 'unknown') if user_details else 'unknown'
    
    # 2. Start with base categories (only Daily Choices and Favourites)
    categories = ["Daily choices", "Favourites"]
    
    # 3. Check user history to unlock mood/fitness categories
    history = fetch_history_from_db(user_id)
    if history or user_id == 'Diya': # Keep all for Diya as historical reference user
        # If user has history, unlock most common mood categories
        categories.extend([
            "Protein is calling",
            "Desserts",
            "Cheat meals",
            "Exams",
        ])
    
    # 4. Check gender for specific categories (Gender-based access, but only for female)
    if gender == 'female' or user_id == 'Diya':
        categories.append("Period is killing")
    
    # 5. Ensure uniqueness and order based on MASTER_CATEGORIES order
    final_categories = []
    for cat in MASTER_CATEGORIES:
        if cat in categories:
            final_categories.append(cat)
            
    return final_categories


# Predefined food items for each category (remains the same)
FOOD_CHOICES = {
    "Daily choices": {
        "Indian": ["Bajra Roti with Dal Palak", "Makai Roti with Chhole Masala", "Jowar Roti with Rajma Masala", "Indian-style Tomato Soup", "Spinach and Garlic Gravy", "Jowar Roti with Baingan Bharta (no chunks)", "Bajra Roti with Mixed Vegetable Gravy"],
        "South Indian": ["Idli Sambar", "Dosa with Coconut Chutney", "Uttapam with Onion and Capsicum", "Tomato Onion Curry", "Lemon Rice with Sambar Gravy", "Rasam Rice with Fried Potatoes (no whole vegetables)", "Plain Dosa with Onion-Capsicum Curry"]
    },
    "Protein is calling": ["Tofu Palak Gravy", "Soya Rice with Masala", "Paneer Butter Masala", "Chhole Bhature", "Rajma Chawal", "Lentil Soup with spices", "Grilled Tofu with a creamy dip", "Paneer Tikka Masala without skewers"],
    "Period is killing": ["Chocolate Ice Cream", "Spicy Noodles", "Cheese Pizza", "French Fries with Dip", "Warm Soup with Garlic Bread", "Mac & Cheese", "Hot Chocolate"],
    "Desserts": ["Gulab Jamun", "Kulfi", "Chocolate Brownie", "Fruit Salad with Ice Cream", "Ras Malai"],
    "Cheat meals": ["Veg Burger with Fries", "Loaded Nachos with Cheese", "Veggie Pizza with extra toppings", "Manchurian Gravy with Hakka Noodles", "Veg Fried Rice"],
    "Exams": ["Khichdi", "Curd Rice with pickle", "Simple Dal Roti", "Vegetable Soup", "Pav Bhaji (easy version)"]
}

# New Lists for Ingredient-Level Mapping
FLAVOR_PROFILES = ["Spicy", "Sweet", "Sour", "Umami", "Bitter", "Salty", "Tangy"]
COOKING_METHODS = ["Fried", "Baked", "Steamed", "Curried (Gravy)", "Grilled", "Stir-fried", "Slow-cooked"]

# ======================================================================================
# Helper Functions
# ======================================================================================

def generate_new_choices(category, current_choices, user_context="for me"):
    """
    Calls the Gemini API to generate more creative food choices for a given category.
    The prompt is adjusted based on the user context.
    """
    if user_context == "for me":
        # Prompt for Diya's preferences
        prompt = f"""
        You are a creative food expert. Based on the category '{category}', suggest three new and delicious food items for a picky vegetarian eater who does not eat eggs.
        The user's preferences are:
        - Only eats gravies and soups, not whole vegetables (except for onion, capsicum, garlic etc).
        - Prefers Jowar, Bajra, and Makai rotis.
        - For 'Daily choices', focus on Indian and South Indian meals.
        - For 'Protein is calling', suggest dishes with tofu, paneer, chhole, or rajma.
        - For 'Period is killing', suggest comfort foods.
        - For 'Exams', suggest easy and quick comfort meals.
        - The current list of choices is: {', '.join(current_choices)}.
        Your response should be a clean, concise JSON array of strings, with exactly three new food names. Do not include any other text, just the JSON.
        Example: ["Dish 1", "Dish 2", "Dish 3"]
        """
    else:
        # Generic prompt for the other user
        prompt = f"""
        You are a creative food expert. Based on the category '{category}', suggest three new and delicious food items for a person who is interested in exploring their palate.
        The current list of choices is: {', '.join(current_choices)}.
        Your response should be a clean, concise JSON array of strings, with exactly three new food names. Do not include any other text, just the JSON.
        Example: ["Dish 1", "Dish 2", "Dish 3"]
        """

    try:
        # FIX: Ensure we use the current recommended model
        model = genai.GenerativeModel('gemini-2.5-flash-preview-09-2025')
        response = model.generate_content(prompt)
        
        if response and response.text:
            try:
                raw_text = response.text.strip('`').replace('json', '').strip()
                new_choices = ast.literal_eval(raw_text)
                if isinstance(new_choices, list) and len(new_choices) == 3:
                    return new_choices
                else:
                    st.warning("Generated response was not a valid list of three items.")
                    return None
            except (ValueError, SyntaxError):
                st.warning("Could not parse the generated choices.")
                return None
    except Exception as e:
        st.error(f"An error occurred while generating new choices: {e}")
        return None
    return None

def initial_role_selection():
    """
    Displays the initial screen for users to select their role (Learner or Giver).
    This function replaces the previous hardcoded mode selection in the sidebar.
    """
    st.title(f"🍽️ Welcome, {st.session_state.current_user}!")
    st.header("Select Your Role")
    st.markdown("---")
    
    st.markdown("Please choose how you will be using the application today:")

    col1, col2 = st.columns(2)
    
    # --- Learner Role ---
    with col1:
        st.subheader("📚 Learner (Training Mode)")
        st.markdown("You are the subject of the learning. You will **log your own meals**, set **fitness goals**, and receive personalized recommendations based on *your* data.")
        if st.button("Use as Myself (Learner)", use_container_width=True, key="role_learner"):
            st.session_state.app_role = "Learner"
            st.session_state.target_user_id = st.session_state.current_user # Target is self
            st.success(f"Mode set: Learner for {st.session_state.current_user}")
            time.sleep(0.5)
            st.rerun()

    # --- Giver Role ---
    with col2:
        st.subheader("🧑‍🍳 Giver (Recommendation Only)")
        st.markdown("You are **cooking for someone else** (a Learner). You can view their recommendations and plans, but you **cannot log data** or edit their preferences. This keeps their palate data clean.")
        
        all_learners = get_all_learner_users()
        
        # Filter out the current logged-in user from the Giver selection pool (Mom shouldn't cook for Mom)
        available_learners = [u for u in all_learners if u != st.session_state.current_user]

        if not available_learners:
             st.warning("No other Learners registered. Please log in as a different user if you want to be a Giver.")
             selected_learner = None
        else:
            # Let the Giver select which Learner they are operating for
            selected_learner = st.selectbox(
                "Who are you cooking for?",
                available_learners,
                key="giver_target_select"
            )

        if st.button("Cook for Learner", use_container_width=True, key="role_giver"):
            if selected_learner:
                st.session_state.app_role = "Giver"
                st.session_state.target_user_id = selected_learner # Target is the selected learner
                st.success(f"Mode set: Giver for **{selected_learner}**")
                time.sleep(0.5)
                st.rerun()
            else:
                 st.error("Please select a Learner profile.")


def main_app():
    """Main application logic for logged-in users."""
    
    # 1. Check for role and target user ID setup
    if 'app_role' not in st.session_state or 'target_user_id' not in st.session_state:
        # If role is not set, force role selection
        initial_role_selection()
        return

    # Assign key variables based on session state
    is_learner_mode = st.session_state.app_role == "Learner"
    target_user_id = st.session_state.target_user_id
    logged_in_user = st.session_state.current_user

    # Fetch target user's details for UI logic
    target_user_details = get_user_details(target_user_id)
    target_user_gender = target_user_details.get('gender', 'unknown') if target_user_details else 'unknown'
    
    # Get dynamic categories for this user
    USER_CATEGORIES = get_user_categories(target_user_id)

    # --- Sidebar ---
    with st.sidebar:
        st.header(f"👤 Logged In: {logged_in_user}")
        if is_learner_mode:
            st.markdown(f"**Mode:** 📚 Learner (Target: **{target_user_id}**)")
        else:
            st.markdown(f"**Mode:** 🧑‍🍳 Giver (Cooking For: **{target_user_id}**)")

        st.markdown("---")
        
        # Period Tracker - Only available if the target user is Female (or the historical 'Diya' profile)
        if (target_user_gender == 'female' or target_user_id == 'Diya'):
            if is_learner_mode:
                 with st.expander("📅 Period Tracker", expanded=False):
                    st.markdown("Your agent will use this to proactively suggest meals when cravings might begin.")
                    
                    client = get_mongo_client()
                    db = client["food_agent_db"]
                    period_tracker_collection = db["period_tracker"]
                    tracker_data = period_tracker_collection.find_one({"user_id": target_user_id})

                    if tracker_data:
                        last_period_date_value = tracker_data.get('last_period_date')
                        if isinstance(last_period_date_value, datetime):
                            last_period_date_value = last_period_date_value.date()
                        else:
                            last_period_date_value = datetime.now().date() - timedelta(days=28)
                        cycle_length_value = tracker_data.get('cycle_length', 28)
                    else:
                        last_period_date_value = datetime.now().date() - timedelta(days=28)
                        cycle_length_value = 28

                    last_period_date = st.date_input("Last Period Start Date", value=last_period_date_value)
                    cycle_length = st.number_input("Average Cycle Length (days)", min_value=1, value=cycle_length_value, key="cycle_length_input")

                    if st.button("Save Tracker Data", use_container_width=True, key="save_tracker_button"):
                        data_to_save = {
                            "user_id": target_user_id,
                            "last_period_date": datetime.combine(last_period_date, datetime.min.time()),
                            "cycle_length": cycle_length
                        }
                        period_tracker_collection.update_one(
                            {"user_id": target_user_id},
                            {"$set": data_to_save},
                            upsert=True
                        )
                        st.success("Period tracker data saved successfully!")
                        st.rerun()

                    today = datetime.now().date()
                    next_period_start = last_period_date + timedelta(days=cycle_length)
                    
                    st.markdown("---")
                    st.markdown("**Your Agent's Predictions:**")
                    
                    predicted_dates = [next_period_start + timedelta(days=i * cycle_length) for i in range(5)]
                    for i, date in enumerate(predicted_dates):
                        st.markdown(f"**{i+1}.** {date.strftime('%B %d, %Y')}")
                        
                    st.markdown("---")
                    
                    days_since_last_period = (today - last_period_date).days
                    days_to_next_period = cycle_length - days_since_last_period

                    # Updated logic to check if period is upcoming or ongoing
                    if days_to_next_period <= 2 and days_to_next_period > 0:
                        st.warning(f"Hey {target_user_id}, your agent knows your period is around the corner. We've got you covered.")
                        if st.button("Get a 'Period is killing' suggestion now!", use_container_width=True, key="proactive_suggestion_button"):
                            st.session_state.proactive_prediction_trigger = True
                            st.session_state.prediction_category = "Period is killing"
                            st.rerun()
                    elif days_since_last_period >= 0 and days_since_last_period <= 5: # Assuming 5-day period
                        st.info(f"Hey {target_user_id}, we know you're on your period, so we have some personalized suggestions to help with the cravings!")
                        if st.button("Get a 'Period is killing' suggestion now!", use_container_width=True, key="proactive_suggestion_button"):
                            st.session_state.proactive_prediction_trigger = True
                            st.session_state.prediction_category = "Period is killing"
                            st.rerun()
            elif target_user_gender == 'female' or target_user_id == 'Diya': # FIX: Added colon to fix SyntaxError
                 with st.expander("📅 Period Tracker (Read Only)", expanded=False):
                     st.info(f"The period tracker for {target_user_id} is view-only in Giver mode.")


        # Fitness Agent - Expandable Container
        if FITNESS_AGENT_AVAILABLE:
            with st.expander("🏃‍♀️ Fitness Agent", expanded=False):
                st.markdown(f"Personalized fitness recommendations for **{target_user_id}**.")
                
                # Get fitness insight
                fitness_insight = get_fitness_insight(target_user_id, get_mongo_client())
                st.info(fitness_insight)
                
                # Get activity-based recommendation
                activity_recommendation = get_activity_recommendation(target_user_id, get_mongo_client())
                if activity_recommendation:
                    st.markdown("---")
                    st.markdown("**Today's Activity-Based Suggestion:**")
                    st.markdown(f"🎯 **{activity_recommendation['type']}**: {activity_recommendation['message']}")
                    
                    if activity_recommendation.get("category"):
                        if st.button(f"Get {activity_recommendation['category']} suggestions", 
                                   key=f"fitness_{activity_recommendation['type']}"):
                            st.session_state.auto_category = activity_recommendation['category']
                            st.rerun()
                
                st.markdown("---")
                st.markdown("**Quick Actions:**")
                
                # Manual activity input (for testing/backup)
                if is_learner_mode:
                    st.markdown("**Manual Activity Input (for testing):**")
                    activity_type = st.selectbox(
                        "Activity Level Today:",
                        ["Low Activity", "Moderate Activity", "High Activity", "Workout Day"],
                        key="manual_activity_input"
                    )
                    
                    if st.button("Get Activity-Based Suggestion", use_container_width=True, key="manual_activity_button"):
                        st.session_state.manual_activity_trigger = True
                        st.session_state.manual_activity_type = activity_type
                        st.rerun()
                else:
                    # Giver mode: Display current activity assumption, but no input
                    st.info(f"To log activity, please use the {target_user_id} Learner profile.")
                
                # S Health connection status (Placeholder)
                st.markdown("---")
                st.markdown("**S Health Connection:**")
                if st.button("🔗 Connect to S Health", use_container_width=True, key="connect_shealth_button"):
                    st.info("S Health integration coming soon! For now, use manual input above.")
                
                # Fitness Dashboard
                st.markdown("---")
                st.markdown("**Fitness Dashboard:**")
                if st.button(f"📊 Open {target_user_id}'s Fitness Dashboard", use_container_width=True, key="open_fitness_dashboard_button"):
                    st.session_state.show_fitness_dashboard = True
                    st.rerun()
        
        # Meal Planner Agent - Expandable Container
        with st.expander("🍽️ Meal Planner Agent", expanded=False):
            st.markdown(f"Plan meals for **{target_user_id}** based on their cravings and history.")
            
            if 'meal_plan' not in st.session_state:
                num_days = st.number_input("How many days to plan?", min_value=1, max_value=7, value=3, key="num_days_input_sidebar")
                meal_plan_category = st.selectbox(
                    "Focus category:",
                    [c for c in USER_CATEGORIES if c != 'Favourites'], # Use filtered categories
                    key="meal_plan_category_input_sidebar"
                )
                
                if st.button("Generate Meal Plan", use_container_width=True, key="generate_plan_button_sidebar"):
                    with st.spinner("Your agent is creating your meal plan..."):
                        history = fetch_history_from_db(target_user_id)
                        category_history = [item for item in history if item['category'] == meal_plan_category]
                        
                        recent_history_str = "\n".join([
                            f"Food: {item['food']}, Rating: {item['rating']}/10, Comments: {item.get('comments', 'None')}"
                            for item in category_history[:5]
                        ])

                        # Pass the specific preferences of the target user
                        general_preferences = get_user_preferences(target_user_id, get_mongo_client())
                        if not general_preferences:
                            # Use the default picky eater template if no preferences are saved
                            general_preferences = "The user is a picky vegetarian eater who does not eat eggs. They prefer gravies and soups, and enjoy Indian and South Indian cuisines."

                        plan_prompt = f"""
                        You are a food expert creating a meal plan for a vegetarian eater. The user wants to plan meals for the next {num_days} days, focusing on the "{meal_plan_category}" category.
                        
                        The user's general preferences are:
                        {general_preferences}
                        
                        Here are some of their past choices and comments for this specific category:
                        {recent_history_str if recent_history_str else "No specific comments for this category yet."}
                        
                        Please create a unique meal plan for each of the {num_days} days. Each plan should include a suggested dish and a brief reason why they might like it, mixing insights from their general preferences and their specific comments.
                        
                        The response must be a clean, concise JSON array of objects. Each object should have a 'day', 'dish', and 'reason' key.
                        
                        Example response:
                        [
                          {{"day": "Day 1", "dish": "Dish 1", "reason": "Reason 1"}},
                          {{"day": "Day 2", "dish": "Dish 2", "reason": "Reason 2"}},
                          {{"day": "Day 3", "dish": "Dish 3", "reason": "Reason 3"}}
                        ]
                        """

                        try:
                            # FIX: Updated model name to the current recommended version
                            model = genai.GenerativeModel('gemini-2.5-flash-preview-09-2025')
                            response = model.generate_content(prompt)
                            
                            if response and response.text:
                                raw_text = response.text.strip('`').replace('json', '').strip()
                                meal_plan = ast.literal_eval(raw_text)
                                if isinstance(meal_plan, list) and len(meal_plan) == num_days:
                                    st.session_state['meal_plan'] = meal_plan
                                    st.session_state['meal_plan_category'] = meal_plan_category
                                    st.session_state['meal_plan_days'] = num_days
                                else:
                                    st.error("The AI agent provided an invalid response format.")
                            else:
                                st.error("Sorry, your agent couldn't create a meal plan right now.")
                        except Exception as e:
                            st.error(f"An error occurred while creating the meal plan: {e}")
                    
                    st.rerun()
            
            # Display and rate the generated meal plan within the sidebar container
            if 'meal_plan' in st.session_state and st.session_state.meal_plan:
                st.markdown("---")
                st.markdown("**Generated Meal Plan:**")
                
                meal_feedback = []
                for i, item in enumerate(st.session_state.meal_plan):
                    st.markdown(f"**{item['day']}:** {item['dish']}")
                    st.caption(f"Reason: {item['reason']}")
                    
                    if is_learner_mode:
                        # Individual rating for each meal - only visible to Learner
                        rating = st.select_slider(
                            f"Rate '{item['dish']}' (1-10):",
                            options=range(1, 11),
                            value=5,
                            key=f"plan_rating_{i}_sidebar"
                        )
                        comments = st.text_area(
                            f"Comments for '{item['dish']}' (optional):",
                            placeholder="e.g., The flavor was good, but it was too spicy.",
                            key=f"plan_comments_input_{i}_sidebar"
                        )
                        
                        meal_feedback.append({
                            "dish": item['dish'],
                            "category": st.session_state.meal_plan_category,
                            "rating": rating,
                            "comments": comments,
                            "reason": item['reason']
                        })
                        
                        st.markdown("---")
                    else:
                        st.info("Log-in disabled in Giver mode. Recommendations only.")
                        st.markdown("---")


                if is_learner_mode and st.button("Save Plan", key="save_meal_plan_button_sidebar"):
                    with st.spinner("Saving meal plan..."):
                        for feedback in meal_feedback:
                            data_to_save = {
                                "user_id": target_user_id,
                                "category": feedback['category'],
                                "food": feedback['dish'],
                                "rating": feedback['rating'],
                                "comments": f"Meal plan suggestion: {feedback['dish']} | {feedback['comments']}",
                                "timestamp": time.time()
                            }
                            save_to_db(data_to_save)
                    st.success("Meal plan saved to history!")
                    del st.session_state.meal_plan
                    del st.session_state.meal_plan_category
                    del st.session_state.meal_plan_days
                    st.rerun()
                elif not is_learner_mode:
                    st.markdown("**Note:** Only Learner profiles can save meal plan ratings and history.")


        # Agentic Intelligence Features - Expandable Container (Read access for Giver)
        if AGENTIC_FEATURES_AVAILABLE:
            with st.expander("🤖 Your AI Food Agent", expanded=False):
                st.markdown(f"Agent insights for **{target_user_id}**.")
                
                # Get a quick insight
                insight = get_quick_insight(target_user_id, get_mongo_client())
                st.info(insight)
                
                # Get proactive notification if any
                notification = get_proactive_notification(target_user_id, get_mongo_client())
                if notification:
                    priority_color = {
                        "high": "🔴",
                        "medium": "🟡", 
                        "low": "🟢"
                    }.get(notification["priority"], "⚪")
                    
                    st.markdown(f"{priority_color} **{notification['type'].title()}**: {notification['message']}")
                    
                    if notification.get("category"):
                        if st.button(f"Get {notification['category']} suggestions", 
                                   key=f"notification_{notification['type']}"):
                            st.session_state.auto_category = notification['category']
                            st.rerun()
                
                st.markdown("---")
                st.markdown("**Quick Actions:**")
                
                # Quick access to agentic dashboard
                if st.button(f"📊 View Full {target_user_id}'s Dashboard", use_container_width=True, key="view_dashboard_sidebar"):
                    st.session_state.show_agentic_dashboard = True
                    st.rerun()
                
                # Quick pattern check
                if st.button(f"🔍 Check {target_user_id}'s Patterns", use_container_width=True, key="check_patterns_sidebar"):
                    st.session_state.quick_pattern_check = True
                    st.rerun()
        
        st.markdown("---")
        # Role/User management buttons
        st.button("🔄 Change Role/Learner", use_container_width=True, key="change_role_button", on_click=lambda: st.session_state.pop('app_role', None))
        if st.button("🚪 Logout", use_container_width=True, key="logout_button"):
            st.session_state.is_authenticated = False
            st.session_state.current_user = None
            st.session_state.pop('app_role', None) # Clear role state on logout
            st.session_state.pop('target_user_id', None)
            st.rerun()


    # --- Main Content Area ---
    st.title(f"🍽️ Palate Assistant for **{target_user_id}**")
    st.markdown(f"Logged in as **{logged_in_user}** ({st.session_state.app_role} Mode)")
    st.markdown("---")
    
    # 2. General Food Preferences - Only editable by Learner
    if is_learner_mode:
        st.markdown("### 📝 General Food Preferences")
        st.markdown("Tell your agent about your likes and dislikes. This helps it understand your unique palate.")
        
        user_preferences_text = st.text_area(
            "Enter your preferences here:",
            value=get_user_preferences(target_user_id, get_mongo_client()),
            height=150,
            placeholder="e.g., I don't like cashews in my food but like them plain. I'm allergic to peanuts. I love spicy and tangy flavors."
        )
        
        if st.button("Save Preferences", key="save_preferences_button"):
            with st.spinner("Saving preferences..."):
                save_user_preferences(target_user_id, get_mongo_client(), user_preferences_text)
                st.session_state.user_preferences_text = user_preferences_text
                st.success("Your preferences have been saved!")
                st.rerun()
    else:
        # Giver Mode: Display preferences as read-only info
        st.markdown("### 📝 General Food Preferences (Read Only)")
        giver_prefs = get_user_preferences(target_user_id, get_mongo_client()) or "No specific preferences saved yet."
        st.info(f"**{target_user_id}'s Preferences:** {giver_prefs}")


    # Handle prediction triggers: proactive, auto-category, and manual
    # NOTE: The prediction logic needs to be carefully ordered to prevent proactive triggers from 
    # overriding manual dropdown selection after the user hits the button.
    
    trigger_prediction = False
    
    # Priority 1: Check for manual button press.
    if 'manual_prediction_trigger' in st.session_state and st.session_state.manual_prediction_trigger:
        prediction_category = st.session_state.prediction_category
        del st.session_state.manual_prediction_trigger
        trigger_prediction = True

    # Priority 2: Check for proactive/activity triggers. These should only fire if no manual input overrides them.
    elif ('proactive_prediction_trigger' in st.session_state and st.session_state.proactive_prediction_trigger) or \
         ('auto_category' in st.session_state and st.session_state.auto_category) or \
         ('manual_activity_trigger' in st.session_state and st.session_state.manual_activity_trigger):
        
        if 'auto_category' in st.session_state:
            prediction_category = st.session_state.auto_category
            del st.session_state.auto_category
        elif 'manual_activity_trigger' in st.session_state and st.session_state.manual_activity_trigger:
            manual_activity_type = st.session_state.get('manual_activity_type', 'Moderate Activity')
            activity_data = analyze_activity_data(manual_activity_type)
            prediction_category = activity_data['category']
            del st.session_state.manual_activity_trigger
            del st.session_state.manual_activity_type
        else: # Proactive period trigger
            prediction_category = "Period is killing"
        
        if 'proactive_prediction_trigger' in st.session_state:
             del st.session_state.proactive_prediction_trigger
        
        # FIX: Ensure 'Period is Killing' trigger only fires if the category is available for the user
        if prediction_category == "Period is killing" and "Period is killing" not in USER_CATEGORIES:
            # If the period trigger fires for a male user, ignore it and do not trigger prediction
            trigger_prediction = False
        else:
            trigger_prediction = True


    if trigger_prediction:
        with st.spinner("Your agent is thinking..."):
            
            # Show activity-based message if applicable (only runs if triggered by activity)
            if 'activity_data' in locals():
                st.info(f"🏃‍♀️ **{manual_activity_type}**: {activity_data['message']}")
                st.info(f"🎯 **Nutrition Focus**: {activity_data['nutrition_focus']}")
            
            history = fetch_history_from_db(target_user_id)
            category_history = [item for item in history if item['category'] == prediction_category]
            
            recent_category_history_str = "\n".join([
                f"Food: {item['food']}, Rating: {item['rating']}/10, Comments: {item.get('comments', 'None')}" 
                for item in category_history[:5]
            ])
            
            # Get user's general preferences from the database
            general_preferences = get_user_preferences(target_user_id, get_mongo_client())
            # Fallback if no preferences are saved
            if not general_preferences:
                 general_preferences = "The user is a picky vegetarian eater who does not eat eggs. They prefer gravies and soups, and enjoy Indian and South Indian cuisines."

            
            prompt = f"""
            You are a food expert assisting a user with their food choices. The user's current eating occasion is "{prediction_category}".
            
            The user's general preferences are:
            {general_preferences}
            
            Here are some of their past choices and comments for this specific category:
            {recent_category_history_str if recent_category_history_str else "No specific comments for this category yet."}
            
            Please suggest exactly three new and delicious food items the user might enjoy for this occasion. For each dish, provide a brief, personalized reason why they might like it, mixing insights from their general preferences and their specific comments.
            
            The response must be a clean, concise JSON array of objects, with each object having a 'dish' and a 'reason' key. Do not include any other text, just the JSON.
            
            Example response:
            [
              {{"dish": "Dish 1", "reason": "Reason 1"}},
              {{"dish": "Dish 2", "reason": "Reason 2"}},
              {{"dish": "Dish 3", "reason": "Reason 3"}}
            ]
            """
            
            try:
                # FIX: Updated model name to the current recommended version
                model = genai.GenerativeModel('gemini-2.5-flash-preview-09-2025')
                response = model.generate_content(prompt)
                
                if response and response.text:
                    raw_text = response.text.strip('`').replace('json', '').strip()
                    predicted_choices_with_reasons = ast.literal_eval(raw_text)
                    if isinstance(predicted_choices_with_reasons, list) and len(predicted_choices_with_reasons) == 3:
                        st.session_state['predicted_choices_with_reasons'] = predicted_choices_with_reasons
                        st.session_state['predicted_category'] = prediction_category
                    else:
                        st.error("The AI agent provided an invalid response format.")
                else:
                    st.error("Sorry, your agent couldn't come up with a prediction right now.")
            except Exception as e:
                st.error(f"An error occurred while getting the prediction: {e}")
        
        st.rerun()


    st.divider()
    
    # Agentic Intelligence Dashboard (conditional display) - Read access for Giver
    if AGENTIC_FEATURES_AVAILABLE and st.session_state.get('show_agentic_dashboard', False):
        st.divider()
        st.header(f"🤖 AI Food Agent Dashboard for **{target_user_id}**")
        st.markdown(f"Analyzing patterns for **{target_user_id}**.")
        
        # Import and initialize the agent
        from agentic_intelligence import initialize_agentic_features, display_agentic_dashboard
        
        # NOTE: Pass target_user_id to the agent
        agent = initialize_agentic_features(target_user_id, get_mongo_client())
        display_agentic_dashboard(agent)
        
        # Add a close button
        if st.button("❌ Close Dashboard", key="close_dashboard"):
            del st.session_state.show_agentic_dashboard
            st.rerun()
        
        st.divider()
    
    # Fitness Dashboard (conditional display) - Read access for Giver
    if FITNESS_AGENT_AVAILABLE and st.session_state.get('show_fitness_dashboard', False):
        st.divider()
        st.header(f"🏃‍♀️ Fitness Dashboard for **{target_user_id}**")
        st.markdown(f"Tracking goals for **{target_user_id}**.")
        
        # Get existing fitness goals
        existing_goals = get_fitness_goals(target_user_id, get_mongo_client())
        
        # Fitness Goals and BMI Calculator
        with st.container(border=True):
            st.subheader("🎯 Fitness Goals & BMI Calculator")
            
            col1, col2 = st.columns(2)
            
            with col1:
                st.markdown("**Personal Information:**")
                # Show read-only inputs for Giver, editable for Learner
                if is_learner_mode:
                    weight_kg = st.number_input("Weight (kg)", min_value=30.0, max_value=200.0, value=float(existing_goals.get('weight_kg', 60.0)) if existing_goals else 60.0, step=0.1)
                    height_cm = st.number_input("Height (cm)", min_value=100.0, max_value=200.0, value=float(existing_goals.get('height_cm', 160.0)) if existing_goals else 160.0, step=0.1)
                    age = st.number_input("Age", min_value=13, max_value=100, value=int(existing_goals.get('age', 25)) if existing_goals else 25)
                    gender = st.selectbox("Gender", ["female", "male"], index=0 if (existing_goals and existing_goals.get('gender', 'female') == 'female') else 1)
                    
                    st.markdown("**Activity Level:**")
                    activity_levels = ["sedentary", "light", "moderate", "active", "very_active"]
                    default_activity_index = 2
                    if existing_goals and 'activity_level' in existing_goals:
                        try:
                            activity_index = activity_levels.index(existing_goals['activity_level'])
                        except ValueError:
                            activity_index = default_activity_index
                    else:
                        activity_index = default_activity_index
                    
                    activity_level = st.selectbox(
                        "Daily Activity Level",
                        activity_levels,
                        index=activity_index,
                        format_func=lambda x: {
                            "sedentary": "Sedentary (Little/no exercise)",
                            "light": "Light (1-3 days/week)",
                            "moderate": "Moderate (3-5 days/week)",
                            "active": "Active (6-7 days/week)",
                            "very_active": "Very Active (Hard exercise, physical job)"
                        }[x]
                    )
                    
                    st.markdown("**Fitness Goal:")
                    goals = ["maintain", "lose", "gain"]
                    default_goal_index = 0
                    if existing_goals and 'goal' in existing_goals:
                        try:
                            goal_index = goals.index(existing_goals['goal'])
                        except ValueError:
                            goal_index = default_goal_index
                    else:
                        goal_index = default_goal_index
                    
                    goal = st.selectbox(
                        "Primary Goal",
                        goals,
                        index=goal_index,
                        format_func=lambda x: {
                            "maintain": "Maintain Current Weight",
                            "lose": "Lose Weight",
                            "gain": "Gain Weight"
                        }[x]
                    )
                else:
                    # Giver mode: Display read-only values
                    st.markdown(f"**Weight:** {existing_goals.get('weight_kg', 'N/A')} kg")
                    st.markdown(f"**Height:** {existing_goals.get('height_cm', 'N/A')} cm")
                    st.markdown(f"**Age:** {existing_goals.get('age', 'N/A')}")
                    st.markdown(f"**Gender:** {existing_goals.get('gender', 'N/A').title()}")
                    st.markdown(f"**Activity Level:** {existing_goals.get('activity_level', 'N/A').title()}")
                    st.markdown(f"**Goal:** {existing_goals.get('goal', 'N/A').title()}")

                    # Set mock values for calorie calculation if not saved
                    weight_kg = float(existing_goals.get('weight_kg', 60.0))
                    height_cm = float(existing_goals.get('height_cm', 160.0))
                    age = int(existing_goals.get('age', 25))
                    gender = existing_goals.get('gender', 'female')
                    activity_level = existing_goals.get('activity_level', 'moderate')
                    goal = existing_goals.get('goal', 'maintain')
            
            with col2:
                st.markdown("**BMI & Health Insights:**")
                if is_learner_mode and st.button("Calculate BMI & Calories", use_container_width=True, key="calculate_bmi_button"):
                    # Calculation logic runs only for Learner
                    bmi_data = calculate_bmi(weight_kg, height_cm)
                    calorie_data = calculate_daily_calories(weight_kg, height_cm, age, gender, activity_level, goal)
                    
                    st.session_state.bmi_data = bmi_data
                    st.session_state.calorie_data = calorie_data
                    
                    goals_data = {
                        'weight_kg': weight_kg, 'height_cm': height_cm, 'age': age,
                        'gender': gender, 'activity_level': activity_level, 'goal': goal
                    }
                    if save_fitness_goals(target_user_id, get_mongo_client(), goals_data):
                        st.success("Fitness goals saved successfully!")
                    
                    st.rerun()
                elif not is_learner_mode:
                    # Giver mode button triggers calculation but not saving/editing
                    if st.button(f"View {target_user_id}'s Metrics", use_container_width=True, key="view_metrics_button"):
                        bmi_data = calculate_bmi(weight_kg, height_cm)
                        calorie_data = calculate_daily_calories(weight_kg, height_cm, age, gender, activity_level, goal)
                        st.session_state.bmi_data = bmi_data
                        st.session_state.calorie_data = calorie_data
                        st.rerun()

                # Display BMI results
                if 'bmi_data' in st.session_state:
                    bmi_data = st.session_state.bmi_data
                    st.metric("BMI", f"{bmi_data['bmi']}", bmi_data['category'])
                    st.info(f"**Health Insight:** {bmi_data['health_insight']}")
                    st.info(f"**Meal Focus:** {bmi_data['meal_focus']}")
                
                # Display calorie results
                if 'calorie_data' in st.session_state:
                    calorie_data = st.session_state.calorie_data
                    st.metric("Daily Target Calories", f"{calorie_data['target_calories']}", calorie_data['goal_message'])
                    
                    st.markdown("**Macro Breakdown:**")
                    col_a, col_b, col_c = st.columns(3)
                    with col_a:
                        st.metric("Protein", f"{calorie_data['macros']['protein_g']}g")
                    with col_b:
                        st.metric("Carbs", f"{calorie_data['macros']['carbs_g']}g")
                    with col_c:
                        st.metric("Fat", f"{calorie_data['macros']['fat_g']}g")
        
        # Calorie-Based Meal Suggestions
        if 'calorie_data' in st.session_state:
            st.divider()
            st.subheader("🍽️ Calorie-Based Meal Suggestions")
            
            # Show learning insights
            insights_data = get_fitness_meal_insights(target_user_id, get_mongo_client())
            
            if insights_data['total_meals_rated'] > 0:
                st.info(f"🧠 **{target_user_id}'s Agent Learning Progress:**")
                col_a, col_b, col_c = st.columns(3)
                with col_a:
                    st.metric("Meals Rated", insights_data['total_meals_rated'])
                with col_b:
                    st.metric("Avg Rating", f"{insights_data['avg_rating']}/10")
                with col_c:
                    st.metric("Calorie Preference", insights_data['calorie_preferences'].title())
                
                st.info("💡 **Insights:**")
                for insight in insights_data['insights']:
                    st.write(f"• {insight}")
                
                st.info("🎯 **Recommendations:**")
                for rec in insights_data['recommendations']:
                    st.write(f"• {rec}")
            else:
                st.info(f"🧠 **{target_user_id}'s agent is ready to learn!** Start rating meals to get personalized insights.")
            
            meal_type = st.selectbox(
                "Select Meal Type:",
                ["breakfast", "lunch", "dinner", "snack"],
                format_func=lambda x: x.title(),
                key="meal_type_select"
            )

            # New selectbox for cuisine preference (expanded)
            cuisine_preference = st.selectbox(
                "Add a Cuisine Preference:",
                ["Any", "Indian", "North Indian", "South Indian", "Gujarati", "Italian", "Continental"],
                key="cuisine_preference_select"
            )
            
            if st.button("Get Meal Suggestions", use_container_width=True, key="get_calorie_meals_button"):
                with st.spinner("Generating personalized meal suggestions..."):
                    target_calories = st.session_state.calorie_data['target_calories']
                    # Pass the cuisine preference to the suggestion function
                    meal_suggestions = get_calorie_based_meal_suggestion(
                        target_user_id, get_mongo_client(), target_calories, meal_type, cuisine_preference
                    )
                    st.session_state.meal_suggestions = meal_suggestions
                    st.session_state.last_meal_type = meal_type  # Track last meal type
                    st.session_state.fitness_multi_ratings = {}
                    st.rerun()
            
            # Display meal suggestions with multi-rating functionality
            if 'meal_suggestions' in st.session_state and isinstance(st.session_state.meal_suggestions, dict):
                st.info(st.session_state.meal_suggestions['message'])
                st.info(f"**Target Range:** {st.session_state.meal_suggestions['target_range']}")
                
                # Show learning insight
                if 'learning_insight' in st.session_state.meal_suggestions:
                    st.info(f"🧠 **Agent Learning:** {st.session_state.meal_suggestions['learning_insight']}")
                
                if st.session_state.meal_suggestions['suggestions']:
                    for i, suggestion in enumerate(st.session_state.meal_suggestions['suggestions']):
                        with st.expander(f"🍽️ {suggestion['dish']} ({suggestion['estimated_cals']} calories)"):
                            st.markdown(f"**Nutrition Focus:** {suggestion['focus']}")
                            st.markdown(f"**Estimated Calories:** {suggestion['estimated_cals']}")
                            
                            if 'personalization' in suggestion:
                                st.info(f"🎯 **Personalized:** {suggestion['personalization']}")
                            
                            st.markdown("---")
                            
                            if is_learner_mode:
                                # Multi-rating: store per-item rating/comments in session
                                st.markdown("**Rate this suggestion to help your agent learn:**")
                                default_rating = 5
                                rating_key = f"fitness_meal_rating_{i}"
                                comments_key = f"fitness_meal_comments_{i}"
                                rating = st.select_slider(
                                    f"Rate '{suggestion['dish']}' (1-10):",
                                    options=range(1, 11),
                                    value=st.session_state.fitness_multi_ratings.get(rating_key, default_rating),
                                    key=rating_key
                                )
                                comments = st.text_area(
                                    f"Comments on '{suggestion['dish']}' (optional):",
                                    placeholder="e.g., Loved the protein content, perfect portion size",
                                    value=st.session_state.fitness_multi_ratings.get(comments_key, ""),
                                    key=comments_key
                                )
                                # Keep latest in a helper dict
                                st.session_state.fitness_multi_ratings[rating_key] = rating
                                st.session_state.fitness_multi_ratings[comments_key] = comments
                            else:
                                st.warning("Ratings are disabled in Giver mode to maintain Learner's data integrity.")
                    
                    if is_learner_mode and st.button("💾 Save All Ratings", key="save_all_fitness_ratings"):
                        saved_count = 0
                        for i, suggestion in enumerate(st.session_state.meal_suggestions['suggestions']):
                            rating_key = f"fitness_meal_rating_{i}"
                            comments_key = f"fitness_meal_comments_{i}"
                            rating_val = st.session_state.fitness_multi_ratings.get(rating_key, 5)
                            comments_val = st.session_state.fitness_multi_ratings.get(comments_key, "")
                            meal_data = {
                                'dish': suggestion['dish'],
                                'meal_type': st.session_state.last_meal_type,
                                'estimated_cals': suggestion['estimated_cals'],
                                'rating': rating_val,
                                'comments': comments_val,
                                'focus': suggestion['focus'],
                                'target_calories': st.session_state.calorie_data['target_calories']
                            }
                            if save_fitness_meal_rating(target_user_id, get_mongo_client(), meal_data):
                                saved_count += 1
                        st.success(f"Saved {saved_count} ratings! Your agent is learning from your feedback.")
                        # Clear ratings state after saving
                        st.session_state.fitness_multi_ratings = {}
                        st.rerun()

                else:
                    st.info("No personalized suggestions found. Try logging more diverse meals to help your agent learn!")
                
                st.info(f"💡 **Nutrition Tip:** {st.session_state.meal_suggestions['nutrition_tip']}")
                
                if st.button("🔄 Refresh Learning Insights", key="refresh_insights_button"):
                    st.rerun()
        
        # Add a close button
        if st.button("❌ Close Fitness Dashboard", key="close_fitness_dashboard"):
            del st.session_state.show_fitness_dashboard
            if 'bmi_data' in st.session_state:
                del st.session_state.bmi_data
            if 'calorie_data' in st.session_state:
                del st.session_state.calorie_data
            if 'meal_suggestions' in st.session_state:
                del st.session_state.meal_suggestions
            if 'fitness_multi_ratings' in st.session_state:
                del st.session_state.fitness_multi_ratings
            st.rerun()
        
        st.divider()
    
    # Quick Pattern Check (conditional display) - Read access for Giver
    if AGENTIC_FEATURES_AVAILABLE and st.session_state.get('quick_pattern_check', False):
        st.divider()
        st.header(f"🔍 Food Patterns for **{target_user_id}**")
        
        # Import and initialize the agent for quick check
        from agentic_intelligence import initialize_agentic_features
        
        agent = initialize_agentic_features(target_user_id, get_mongo_client())
        user_data = agent.get_user_patterns()
        
        if user_data["patterns"]:
            st.subheader("💡 Quick Insights")
            for insight in user_data["insights"][:3]:  # Show only first 3 insights
                st.info(insight)
            
            # Show category preferences
            if user_data["patterns"].get("category_preferences"):
                st.subheader("📊 Category Preferences")
                for category, data in user_data["patterns"]["category_preferences"].items():
                    if data["count"] >= 2:  # Only show categories with enough data
                        avg_rating = data["avg_rating"]
                        count = data["count"]
                        st.metric(
                            label=category,
                            value=f"{avg_rating:.1f}/10",
                            delta=f"{count} choices"
                        )
        else:
            st.info("Your agent needs more data to learn your patterns. Start rating your food choices!")
        
        # Add a close button
        if st.button("❌ Close Pattern Check", key="close_pattern_check"):
            del st.session_state.quick_pattern_check
            st.rerun()
        
        st.divider()

    # 3. Log New Food Choice - Only available to Learner
    if is_learner_mode:
        st.header("Log a New Food Choice")
        st.markdown(f"Enter the meal you ate to train your agent. Your data will only be associated with **{target_user_id}**.")

        with st.container(border=True):
            if 'selected_category' not in st.session_state:
                st.session_state.selected_category = USER_CATEGORIES[0] if USER_CATEGORIES else MASTER_CATEGORIES[0]
            if 'chosen_food' not in st.session_state:
                st.session_state.chosen_food = ""
            if 'auto_fill' not in st.session_state:
                st.session_state.auto_fill = False
            
            # FIX: Use the dynamically filtered USER_CATEGORIES
            selected_category = st.selectbox(
                "Choose an Eating Occasion",
                USER_CATEGORIES,
                index=USER_CATEGORIES.index(st.session_state.selected_category) if st.session_state.selected_category in USER_CATEGORIES else 0,
                key="log_category",
                help="Select the category that best describes your current meal."
            )
            
            if selected_category != st.session_state.selected_category:
                st.session_state.selected_category = selected_category
                st.session_state.chosen_food = ""
                st.session_state.auto_fill = False

            chosen_food = ""
            if selected_category == "Favourites":
                chosen_food = st.text_input(
                    "Enter your favourite food:",
                    value=st.session_state.chosen_food if st.session_state.auto_fill else "",
                    placeholder="e.g., Spicy Jalapeno Pasta",
                    key="fav_food_input"
                )
            else:
                category_choices = []
                if selected_category in FOOD_CHOICES:
                    if selected_category == "Daily choices":
                        for cuisine, meals in FOOD_CHOICES[selected_category].items():
                            category_choices.extend([f"{meal} ({cuisine})" for meal in meals])
                    else:
                        category_choices = FOOD_CHOICES[selected_category]

                choices_with_custom = ["-- Select or Enter a Dish --"] + category_choices + ["-- Enter my own --"]
                
                initial_index = 0
                if st.session_state.auto_fill and st.session_state.chosen_food:
                    for i, choice in enumerate(choices_with_custom):
                        if choice == st.session_state.chosen_food or (choice != "-- Select or Enter a Dish --" and choice != "-- Enter my own --" and st.session_state.chosen_food in choice):
                            initial_index = i
                            break
                    if initial_index == 0:
                        initial_index = len(choices_with_custom) - 1
                
                chosen_food_option = st.selectbox(
                    "Select the food you chose",
                    choices_with_custom,
                    index=initial_index,
                    key="food_option_select",
                    help="Choose from the curated list or enter a new one."
                )

                if chosen_food_option == "-- Enter my own --":
                    chosen_food = st.text_input(
                        "Enter your dish here:",
                        value=st.session_state.chosen_food if st.session_state.auto_fill else "",
                        placeholder="e.g., Creamy Mushroom Soup",
                        key="custom_food_input"
                    )
                else:
                    chosen_food = chosen_food_option.split(' (')[0] if chosen_food_option and chosen_food_option != "-- Select or Enter a Dish --" else ""
            
            if st.session_state.auto_fill:
                st.session_state.auto_fill = False

            rating = st.select_slider(
                "Rate your choice (1 = Dislike, 10 = Love)",
                options=range(1, 11),
                value=5,
                key="food_rating"
            )
            
            comments = st.text_area(
                "Your comments on this dish (optional):",
                placeholder="e.g., The paneer was super soft and the gravy was creamy.",
                key="food_comments_input"
            )

            # --- New Ingredient-Level Fields ---
            st.markdown("---")
            st.subheader("Detail Your Meal (For Better Agent Training)")

            key_ingredients = st.text_input(
                "Key Ingredients (comma-separated):",
                placeholder="e.g., Paneer, Spinach, Ginger, Garlic",
                key="key_ingredients_input"
            )

            flavor_profile = st.multiselect(
                "Dominant Flavor Profile:",
                options=FLAVOR_PROFILES,
                default=[],
                key="flavor_profile_select"
            )

            cooking_method = st.selectbox(
                "Primary Cooking Method:",
                options=["-- Select --"] + COOKING_METHODS,
                key="cooking_method_select"
            )
            # --- End New Fields ---
            
            st.markdown("---")
            st.subheader("Or, Define a New Eating Occasion")
            new_category_input = st.text_input(
                "Enter a New Custom Mood/Category (e.g., 'Pre-Workout Fuel'):",
                key="new_category_input"
            )

            if st.button("Save Choice", use_container_width=True, key="save_button"):
                if chosen_food and chosen_food != "-- Select or Enter a Dish --":
                    
                    final_category = selected_category
                    if new_category_input:
                        final_category = new_category_input
                        # Dynamically add the new category to the master list (session scope only)
                        # NOTE: This only adds to the in-memory MASTER_CATEGORIES list for the current session.
                        # For true persistence across sessions for custom categories, a new database collection would be needed.
                        if final_category not in MASTER_CATEGORIES:
                            MASTER_CATEGORIES.append(final_category)
                        st.session_state.selected_category = final_category

                    data_to_save = {
                        "user_id": target_user_id,
                        "category": final_category,
                        "food": chosen_food,
                        "rating": rating,
                        "comments": comments,
                        "timestamp": time.time(),
                        # --- SAVE NEW FIELDS ---
                        "key_ingredients": [i.strip() for i in key_ingredients.split(',') if i.strip()],
                        "flavor_profile": flavor_profile,
                        "cooking_method": cooking_method if cooking_method != "-- Select --" else None
                        # --- END SAVE NEW FIELDS ---
                    }
                    save_to_db(data_to_save)
                    st.success(f"Saved: '{chosen_food}' with a rating of {rating}/10 for {target_user_id} under category '{final_category}'.")
                    st.rerun()
                else:
                    st.warning("Please select or enter a food item.")
        
        st.divider()


    # 4. Ask Your Agent for a Prediction (Available to both Learner and Giver)
    st.header("Ask Your Agent for a Prediction")
    # FIX: Updated Giver wording
    st.markdown(f"Let your agent suggest a food item for **{target_user_id}** based on their current eating occasion.")

    with st.container(border=True):
        prediction_category = st.selectbox(
            "Current Eating Occasion for Learner",
            [c for c in USER_CATEGORIES if c != 'Favourites'], # Use filtered categories for prediction, excluding Favourites
            key="predict_category",
            help="Select the current need, and your agent will suggest something for the Learner."
        )

        col1, col2 = st.columns(2)

        with col1:
            # FIX: Added required session state flags to trigger the prediction logic in the main app loop
            if st.button(f"Get Personalized Suggestions for **{target_user_id}**", use_container_width=True, key="get_prediction_button"):
                st.session_state.manual_prediction_trigger = True # Signal that a manual prediction was requested
                st.session_state.prediction_category = prediction_category # Store the category selected by the user
                st.rerun()

        with col2:
            if st.button("Generate More Choices", use_container_width=True, key="generate_choices_button"):
                with st.spinner("Generating new ideas..."):
                    current_choices = []
                    if prediction_category in FOOD_CHOICES:
                        if prediction_category == "Daily choices":
                            for meals in FOOD_CHOICES[prediction_category].values():
                                current_choices.extend(meals)
                        else:
                            current_choices = FOOD_CHOICES[prediction_category]
                    
                    user_context = "for me" if is_learner_mode else "for the learner"
                    new_choices = generate_new_choices(prediction_category, current_choices, user_context=user_context)
                    if new_choices:
                        st.session_state['generated_choices'] = new_choices
                        st.session_state['generated_category'] = prediction_category
                        st.rerun()

    if 'predicted_choices_with_reasons' in st.session_state and st.session_state.predicted_choices_with_reasons:
        st.divider()
        # FIX: Updated Giver wording
        st.subheader(f"Your AI Agent's Suggestions for **{target_user_id}**")
        st.markdown(f"Suggestions for the **{st.session_state.predicted_category}** craving:")
        
        with st.container(border=True):
            if 'show_predicted_rating' not in st.session_state:
                st.session_state.show_predicted_rating = False
            
            for i, item in enumerate(st.session_state.predicted_choices_with_reasons):
                st.markdown(f"**{item['dish']}**")
                st.caption(f"Reason: {item['reason']}")
                
                if is_learner_mode and st.button(f"I'd like to rate '{item['dish']}'", key=f"rate_predicted_{i}"):
                    st.session_state['show_predicted_rating'] = True
                    st.session_state['food_to_rate'] = item['dish']
                    st.session_state['category_to_rate'] = st.session_state.predicted_category
                    st.rerun()
                elif not is_learner_mode:
                    st.caption("Rating is disabled in Giver mode.")
            
            if st.session_state.show_predicted_rating and st.session_state.food_to_rate and is_learner_mode:
                st.divider()
                st.write(f"**Rating:** {st.session_state.food_to_rate}")
                predicted_rating = st.select_slider(
                    "Rate your choice (1 = Dislike, 10 = Love)",
                    options=range(1, 11),
                    value=5,
                    key="predicted_rating_slider"
                )
                
                predicted_comments = st.text_area(
                    "Your comments on this dish (optional):",
                    placeholder="e.g., The paneer was super soft and the gravy was creamy.",
                    key="predicted_food_comments_input"
                )

                col1, col2 = st.columns(2)
                with col1:
                    if st.button("Save Suggestion", key="save_predicted"):
                        data_to_save = {
                            "user_id": target_user_id,
                            "category": st.session_state.category_to_rate,
                            "food": st.session_state.food_to_rate,
                            "rating": predicted_rating,
                            "comments": predicted_comments,
                            "timestamp": time.time()
                        }
                        save_to_db(data_to_save)
                        st.success(f"Saved: '{st.session_state.food_to_rate}' with a rating of {predicted_rating}/10.")
                        
                        st.session_state.predicted_choices_with_reasons = [
                            item for item in st.session_state.predicted_choices_with_reasons if item['dish'] != st.session_state.food_to_rate
                        ]

                        if not st.session_state.predicted_choices_with_reasons:
                            del st.session_state.predicted_choices_with_reasons
                            del st.session_state.predicted_category
                        
                        st.session_state.show_predicted_rating = False
                        st.session_state.food_to_rate = None
                        st.session_state.category_to_rate = None
                        st.rerun()
                
                with col2:
                    if st.button("Cancel Rating", key="cancel_predicted"):
                        st.session_state.show_predicted_rating = False
                        st.session_state.food_to_rate = None
                        st.session_state.category_to_rate = None
                        st.rerun()

            if st.button("Clear All Suggestions", key="clear_all_predictions"):
                del st.session_state.predicted_choices_with_reasons
                del st.session_state.predicted_category
                if 'show_predicted_rating' in st.session_state:
                    del st.session_state.show_predicted_rating
                if 'food_to_rate' in st.session_state:
                    del st.session_state.food_to_rate
                if 'category_to_rate' in st.session_state:
                    del st.session_state.category_to_rate
                st.rerun()


    if 'generated_choices' in st.session_state and st.session_state.generated_choices:
        st.divider()
        st.subheader("Generated Choices")
        st.info(f"Here are some new ideas for the '{st.session_state.generated_category}' category:")

        with st.container(border=True):
            generated_food = st.selectbox(
                "Select a generated choice to rate and save:",
                st.session_state.generated_choices,
                key="generated_food_select"
            )
            
            if is_learner_mode:
                generated_rating = st.select_slider(
                    "Rate your choice (1 = Dislike, 10 = Love)",
                    options=range(1, 11),
                    value=5,
                    key="generated_rating"
                )
                
                generated_comments = st.text_area(
                    "Your comments on this dish (optional):",
                    placeholder="e.g., The paneer was super soft and the gravy was creamy.",
                    key="generated_food_comments_input"
                )
                
                col1, col2 = st.columns(2)
                with col1:
                    if st.button("Save Generated Choice", key="save_generated"):
                        data_to_save = {
                            "user_id": target_user_id,
                            "category": st.session_state.generated_category,
                            "food": generated_food,
                            "rating": generated_rating,
                            "comments": generated_comments,
                            "timestamp": time.time()
                        }
                        save_to_db(data_to_save)
                        st.success(f"Saved: '{generated_food}' with a rating of {generated_rating}/10 for {target_user_id}.")
                        
                        st.session_state.generated_choices.remove(generated_food)

                        if not st.session_state.generated_choices:
                            del st.session_state.generated_choices
                            del st.session_state.generated_category
                        st.rerun()
                
                with col2:
                    if st.button("Cancel", key="cancel_generated"):
                        del st.session_state.generated_choices
                        del st.session_state.generated_category
                        st.rerun()
            else:
                st.warning("Data logging is disabled in Giver mode.")
                if st.button("Clear Generated List", key="cancel_generated"):
                    del st.session_state.generated_choices
                    del st.session_state.generated_category
                    st.rerun()

    # 5. History - Only available to Learner
    st.divider()
    if is_learner_mode:
        st.header("Your Food Choice History")
        st.markdown(f"Review your past choices to identify patterns for **{target_user_id}**.")

        if 'history_page' not in st.session_state:
            st.session_state.history_page = 1
        
        history_per_page = 5
        
        full_history = fetch_history_from_db(target_user_id)
        total_items = len(full_history)
        
        if total_items > 0:
            end_index = st.session_state.history_page * history_per_page
            start_index = end_index - history_per_page
            
            history_to_display = full_history[start_index:end_index]

            for item in history_to_display:
                with st.expander(f"{item['food']} (Rated: {item['rating']}/10)"):
                    st.write(f"**Eating Occasion:** {item['category']}")
                    st.write(f"**Rating:** {item['rating']}/10")
                    if item.get('comments'):
                        st.write(f"**Comments:** {item['comments']}")
                    # Display new ingredient data if available
                    ingredients_display = ', '.join(item.get('key_ingredients', [])) or 'N/A'
                    flavor_display = ', '.join(item.get('flavor_profile', [])) or 'N/A'
                    cooking_display = item.get('cooking_method', 'N/A')

                    st.write(f"**Key Ingredients:** {ingredients_display}")
                    st.write(f"**Flavor Profile:** {flavor_display}")
                    st.write(f"**Cooking Method:** {cooking_display}")

                    st.write(f"**Date:** {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(item['timestamp']))}")
            
            if end_index < total_items:
                if st.button("Show More History", use_container_width=True):
                    st.session_state.history_page += 1
                    st.rerun()
            else:
                st.info("You have reached the end of your food history.")
        else:
            st.info(f"No food choices logged yet for **{target_user_id}**. Start adding some above!")
    else:
        st.header(f"Food Choice History for **{target_user_id}**")
        st.warning("History viewing is disabled in Giver mode. Please ask the Learner to view their history in their profile.")


    # Floating chat icon and window (moved to bottom-left)
    if 'show_chat_window' not in st.session_state:
        st.session_state.show_chat_window = False

    with st.container():
        st.markdown(
            """
            <style>
            .chat-icon-container {
                position: fixed;
                bottom: 20px;
                left: 20px;
                z-index: 1000;
            }
            .chat-window {
                position: fixed;
                bottom: 20px;
                left: 20px;
                width: 350px;
                height: 500px;
                border-radius: 15px;
                box-shadow: 0 4px 12px rgba(0,0,0,0.2);
                overflow: hidden;
                z-index: 999;
                display: flex;
                flex-direction: column;
                background-color: #0e1117;
            }
            .chat-header {
                background-color: #262730;
                color: white;
                padding: 10px;
                display: flex;
                justify-content: space-between;
                align-items: center;
                border-top-left-radius: 15px;
                border-top-right-radius: 15px;
            }
            .chat-body {
                flex-grow: 1;
                padding: 10px;
                overflow-y: auto;
            }
            .user-message {
                text-align: right;
                background-color: #1a433f;
                padding: 8px;
                border-radius: 10px;
                margin: 5px;
            }
            .agent-message {
                text-align: left;
                background-color: #2d2d2d;
                padding: 8px;
                border-radius: 10px;
                margin: 5px;
            }
            .chat-footer {
                padding: 10px;
                border-top: 1px solid #333;
                background-color: #262730;
                display: flex;
            }
            </style>
            """,
            unsafe_allow_html=True
        )

        # Bottom-left cloud icon using a standard Streamlit button for reliability
        if not st.session_state.show_chat_window:
            with st.container():
                st.markdown('<div class="chat-icon-container">', unsafe_allow_html=True)
                if st.button("☁️", key="open_chat_button"):
                    st.session_state.show_chat_window = True
                    st.rerun()
                st.markdown('</div>', unsafe_allow_html=True)
        else:
            with st.container():
                st.markdown('<div class="chat-window">', unsafe_allow_html=True)
                
                # --- Chat Header (needs a small custom fix for the close button since Streamlit buttons don't work well inside custom HTML containers)
                # Instead of a close button inside the container, we rely on the floating icon outside
                st.markdown(
                    '<div class="chat-header"><span>AI Agent Chat</span></div>',
                    unsafe_allow_html=True
                )
                
                # Close button placed outside the main chat window container but styled to look like it's part of the header
                if st.button("❌", key="close_chat_button_fixed"):
                     st.session_state.show_chat_window = False
                     st.rerun()

                with st.container():
                    chat_history_container = st.container()

                    # Chat history (general, not fitness-only)
                    if 'chat_history' not in st.session_state:
                        st.session_state.chat_history = [{'role': 'model', 'parts': ['Hello! I am your personal food agent. Ask me anything about your food preferences or to get suggestions!']}]

                    with chat_history_container:
                        for chat in st.session_state.chat_history:
                            role = chat['role']
                            message = chat['parts'][0]
                            if role == 'user':
                                st.markdown(f'<div class="user-message">{message}</div>', unsafe_allow_html=True)
                            else:
                                st.markdown(f'<div class="agent-message">{message}</div>', unsafe_allow_html=True)

                    # Chat input
                    with st.container():
                        user_input = st.chat_input("Ask MoOdMeNU anything...", key="chat_input")
                        if user_input:
                            st.session_state.chat_history.append({'role': 'user', 'parts': [user_input]})
                            with st.spinner("MoOdMeNU is thinking..."):
                                client = get_mongo_client()
                                # NOTE: Conversational agent uses the target_user_id for context
                                response = process_conversational_input(target_user_id, client, st.session_state.chat_history)
                                st.session_state.chat_history.append({'role': 'model', 'parts': [response]})
                            st.rerun()

                st.markdown('</div>', unsafe_allow_html=True)


# --- Application Entry Point ---
if __name__ == "__main__":
    st.set_page_config(
        page_title="My AI Food Agent",
        layout="wide",
        initial_sidebar_state="expanded"
    )
    if not check_login():
        create_user_page()
    else:
        # Check for role selection after successful login
        if 'app_role' not in st.session_state or 'target_user_id' not in st.session_state:
            initial_role_selection()
        else:
            main_app()