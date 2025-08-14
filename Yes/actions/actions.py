from typing import Any, Text, Dict, List
from rasa_sdk import Action, Tracker
from rasa_sdk.executor import CollectingDispatcher
from rasa_sdk.forms import FormValidationAction
from rasa_sdk.events import SlotSet, AllSlotsReset
import redis
import json
import uuid
from datetime import datetime
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Redis connection setup
try:
    # Connect to Redis (adjust host, port, password as needed)
    redis_client = redis.Redis(
        host='localhost',  # Change to your Redis host
        port=6379,         # Change to your Redis port
        password=None,     # Add password if required
        decode_responses=True,  # This ensures strings are returned instead of bytes
        db=0              # Redis database number
    )
    # Test connection
    redis_client.ping()
    logger.info("✅ Successfully connected to Redis!")
except redis.ConnectionError as e:
    logger.error(f"❌ Failed to connect to Redis: {e}")
    redis_client = None

class ActionSubmitTicket(Action):
    def name(self) -> Text:
        return "action_submit_ticket"

    def run(self, dispatcher: CollectingDispatcher,
            tracker: Tracker,
            domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        
        name = tracker.get_slot("name")
        issue = tracker.get_slot("issue")
        department = tracker.get_slot("department")
        
        if not name or not issue or not department:
            dispatcher.utter_message(text="❌ Please make sure all details (name, issue, department) are provided.")
            return []
        
        if not redis_client:
            dispatcher.utter_message(text="❌ Database connection error. Please try again later.")
            return []
        
        try:
            # Generate unique ticket ID
            ticket_id = str(uuid.uuid4())[:8]  # Short UUID
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            
            # Create ticket data
            ticket = {
                "ticket_id": ticket_id,
                "name": name,
                "issue": issue,
                "department": department,
                "status": "open",
                "created_at": timestamp,
                "updated_at": timestamp
            }
            
            # Store in Redis
            # Method 1: Store as JSON string with ticket ID as key
            redis_client.set(f"ticket:{ticket_id}", json.dumps(ticket))
            
            # Method 2: Store in a Redis list for easy retrieval of all tickets
            redis_client.lpush("all_tickets", json.dumps(ticket))
            
            # Method 3: Store in a Redis hash for the ticket
            redis_client.hset(f"ticket_hash:{ticket_id}", mapping=ticket)
            
            # Method 4: Add to department-specific set
            redis_client.sadd(f"dept:{department.lower()}", ticket_id)
            
            # Increment ticket counter
            total_tickets = redis_client.incr("ticket_counter")
            
            logger.info(f"✅ Ticket {ticket_id} stored in Redis successfully")
            
            # Send confirmation to user
            dispatcher.utter_message(
                text=f"✅ Thanks {name}! Your ticket #{ticket_id} about '{issue}' has been submitted for the {department} department. We'll get back to you soon."
            )
            
            # Display ticket summary
            dispatcher.utter_message(
                text=f"📋 Ticket Details:\n"
                     f"🎫 ID: {ticket_id}\n"
                     f"👤 Name: {name}\n"
                     f"🐛 Issue: {issue}\n"
                     f"🏢 Department: {department}\n"
                     f"⏰ Created: {timestamp}\n"
                     f"📊 Total Tickets: {total_tickets}"
            )
            
        except Exception as e:
            logger.error(f"❌ Error storing ticket in Redis: {e}")
            dispatcher.utter_message(text="❌ Error saving your ticket. Please try again.")
        
        return []

class ActionClearSlots(Action):
    def name(self) -> Text:
        return "action_clear_slots"

    def run(self, dispatcher: CollectingDispatcher,
            tracker: Tracker,
            domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        
        # Clear all form slots after ticket submission
        return [
            SlotSet("name", None),
            SlotSet("issue", None),
            SlotSet("department", None)
        ]

class ActionViewTickets(Action):
    def name(self) -> Text:
        return "action_view_tickets"

    def run(self, dispatcher: CollectingDispatcher,
            tracker: Tracker,
            domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        
        if not redis_client:
            dispatcher.utter_message(text="❌ Database connection error.")
            return []
        
        try:
            # Get all tickets from Redis list
            tickets_json = redis_client.lrange("all_tickets", 0, -1)
            
            if not tickets_json:
                dispatcher.utter_message(text="📋 No tickets found in the database.")
                return []
            
            dispatcher.utter_message(text="📋 **All Submitted Tickets:**")
            
            for i, ticket_json in enumerate(tickets_json[:5]):  # Show last 5 tickets
                try:
                    ticket = json.loads(ticket_json)
                    dispatcher.utter_message(
                        text=f"🎫 **Ticket #{ticket['ticket_id']}**\n"
                             f"👤 Name: {ticket['name']}\n"
                             f"🐛 Issue: {ticket['issue']}\n"
                             f"🏢 Department: {ticket['department']}\n"
                             f"📊 Status: {ticket['status']}\n"
                             f"⏰ Created: {ticket['created_at']}\n"
                             f"---"
                    )
                except json.JSONDecodeError:
                    continue
                    
            total_count = redis_client.llen("all_tickets")
            if total_count > 5:
                dispatcher.utter_message(text=f"... and {total_count - 5} more tickets")
                
        except Exception as e:
            logger.error(f"❌ Error retrieving tickets: {e}")
            dispatcher.utter_message(text="❌ Error retrieving tickets from database.")
        
        return []

class ActionGetTicketStats(Action):
    def name(self) -> Text:
        return "action_get_ticket_stats"

    def run(self, dispatcher: CollectingDispatcher,
            tracker: Tracker,
            domain: Dict[Text, Any]) -> List[Dict[Text, Any]]:
        
        if not redis_client:
            dispatcher.utter_message(text="❌ Database connection error.")
            return []
        
        try:
            # Get statistics
            total_tickets = redis_client.get("ticket_counter") or 0
            
            # Get department counts
            dept_stats = {}
            for dept in ['it', 'hr', 'finance']:
                count = redis_client.scard(f"dept:{dept}")
                if count > 0:
                    dept_stats[dept.upper()] = count
            
            stats_text = f"📊 **Helpdesk Statistics:**\n"
            stats_text += f"🎫 Total Tickets: {total_tickets}\n"
            
            if dept_stats:
                stats_text += "🏢 **Department Breakdown:**\n"
                for dept, count in dept_stats.items():
                    stats_text += f"   • {dept}: {count} tickets\n"
            
            dispatcher.utter_message(text=stats_text)
            
        except Exception as e:
            logger.error(f"❌ Error getting statistics: {e}")
            dispatcher.utter_message(text="❌ Error retrieving statistics.")
        
        return []

class ValidateHelpdeskForm(FormValidationAction):
    def name(self) -> Text:
        return "validate_helpdesk_form"

    def validate_name(
        self,
        slot_value: Any,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[Text, Any],
    ) -> Dict[Text, Any]:
        """Validate name slot."""
        if slot_value and len(slot_value.strip()) > 0:
            return {"name": slot_value.strip()}
        else:
            dispatcher.utter_message(text="Please provide a valid name.")
            return {"name": None}

    def validate_issue(
        self,
        slot_value: Any,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[Text, Any],
    ) -> Dict[Text, Any]:
        """Validate issue slot."""
        if slot_value and len(slot_value.strip()) > 0:
            return {"issue": slot_value.strip()}
        else:
            dispatcher.utter_message(text="Please describe the issue you're facing.")
            return {"issue": None}

    def validate_department(
        self,
        slot_value: Any,
        dispatcher: CollectingDispatcher,
        tracker: Tracker,
        domain: Dict[Text, Any],
    ) -> Dict[Text, Any]:
        """Validate department slot."""
        valid_departments = ["IT", "HR", "Finance", "Information Technology", "Human Resources"]
        
        if slot_value:
            slot_value = slot_value.strip()
            # Check if the department is valid (case-insensitive)
            for dept in valid_departments:
                if dept.lower() in slot_value.lower():
                    return {"department": dept}
            
            # If not found in valid list, still accept it but suggest valid options
            dispatcher.utter_message(text=f"I've noted '{slot_value}' as the department. Common departments are: IT, HR, Finance.")
            return {"department": slot_value}
        else:
            dispatcher.utter_message(text="Please specify which department this is for (e.g., IT, HR, Finance).")
            return {"department": None}