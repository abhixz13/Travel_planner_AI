"""
Pydantic schemas for structured itinerary components.
All components are strongly typed with validation.
"""

from __future__ import annotations
from enum import Enum
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import List, Literal, Optional
from datetime import time


# ======================== Base Components ========================

class AccommodationOption(BaseModel):
    """A single hotel/lodging option for the trip."""
    name: str = Field(..., description="Hotel name")
    description: str = Field(..., description="Why this is good for the trip (2-3 sentences)")
    price_per_night: int = Field(..., ge=0, description="Price per night in USD")
    features: List[str] = Field(default_factory=list, description="Family-friendly features")
    location: str = Field(..., description="Area/neighborhood")
    booking_url: Optional[str] = Field(None, description="Booking link if available")

    @field_validator('features')
    @classmethod
    def validate_features(cls, v: List[str]) -> List[str]:
        if not v:
            return ["Family-friendly"]
        return v[:5]


class TransportOption(BaseModel):
    """Transportation details for getting to destination."""
    mode: Literal["driving", "flying", "train", "bus", "hybrid"] = Field(..., description="Transport mode")
    duration_minutes: Optional[int] = Field(None, ge=0, description="Travel duration")
    cost_per_person: Optional[int] = Field(None, ge=0, description="Cost per person in USD (e.g., per adult)")
    total_cost_estimate: Optional[int] = Field(None, ge=0, description="Total estimated cost for entire family/group in USD")
    cost_notes: str = Field(default="", description="Price breakdown explanation (e.g., 'for 2 adults, 1 toddler')")
    description: str = Field(..., description="Route details and tips")
    recommendations: List[str] = Field(default_factory=list, description="Travel tips")
    recommended: bool = Field(default=False, description="Recommended option based on traveler needs")
    pros_cons: str = Field(default="", description="Brief pros/cons summary for this option")


class Activity(BaseModel):
    """A single activity at a specific time."""
    name: str = Field(..., description="Activity name")
    type: Literal["attraction", "outdoor", "indoor", "educational", "entertainment"] = Field(
        ..., description="Activity category"
    )
    time_start: str = Field(..., description="Start time (e.g., '09:00 AM')")
    duration_minutes: int = Field(..., ge=15, le=300, description="Duration in minutes")
    cost_adult: Optional[float] = Field(None, ge=0, description="Adult ticket price")
    cost_child: Optional[float] = Field(None, ge=0, description="Child ticket price (3-12)")
    free_under_3: bool = Field(True, description="Free for toddlers under 3")
    description: str = Field(..., description="What to expect (2-3 sentences)")
    tips: List[str] = Field(default_factory=list, description="Practical tips")
    toddler_friendly: bool = Field(True, description="Suitable for toddlers")

    @field_validator('tips')
    @classmethod
    def validate_tips(cls, v: List[str]) -> List[str]:
        return v[:3]


class Restaurant(BaseModel):
    """A dining recommendation at a specific time."""
    name: str = Field(..., description="Restaurant name")
    cuisine: str = Field(..., description="Cuisine type")
    price_range: Literal["$", "$$", "$$$", "$$$$"] = Field(..., description="Price range")
    time: str = Field(..., description="Meal time (e.g., '12:30 PM')")
    meal_type: Literal["breakfast", "lunch", "dinner", "snack"] = Field(..., description="Meal type")
    toddler_friendly_features: List[str] = Field(
        default_factory=list,
        description="Kid-friendly features (high chairs, kids menu, etc.)"
    )
    description: str = Field(..., description="Why recommended (1-2 sentences)")
    average_cost_per_person: Optional[int] = Field(None, ge=0, description="Average cost per person")

    @field_validator('toddler_friendly_features')
    @classmethod
    def validate_features(cls, v: List[str]) -> List[str]:
        if not v:
            return ["Kids welcome"]
        return v[:4]


# ======================== Time Slots (Legacy — kept for backward compat) ========================

class TimeSlot(BaseModel):
    """A scheduled time slot within a day (legacy 3-slot structure)."""
    slot_name: Literal["morning", "afternoon", "evening"] = Field(..., description="Time period")
    time_range: str = Field(..., description="Time range (e.g., '9:00 AM - 12:00 PM')")
    activity: Optional[Activity] = Field(None, description="Activity in this slot")
    restaurant: Optional[Restaurant] = Field(None, description="Restaurant in this slot")


# ======================== New 5-slot schedule ========================

class MealSlot(BaseModel):
    """
    A flexible slot that can contain either an Activity or a Restaurant.
    Used for breakfast, lunch, and evening slots where the content can vary.
    """
    activity: Optional[Activity] = Field(None, description="Activity content for this slot")
    restaurant: Optional[Restaurant] = Field(None, description="Dining content for this slot")


class FullDaySchedule(BaseModel):
    """
    5-slot daily schedule replacing the legacy 3-slot TimeSlot structure.
    Provides named fields: breakfast → morning_activity → lunch → afternoon_activity → evening.
    Each slot is Optional so partial generation still validates.
    """
    breakfast: Optional[MealSlot] = Field(None, description="Morning meal, typically 7:30-9:00 AM")
    morning_activity: Optional[Activity] = Field(None, description="Morning activity, typically 9:30 AM - 12:00 PM")
    lunch: Optional[MealSlot] = Field(None, description="Midday meal, typically 12:30-1:30 PM")
    afternoon_activity: Optional[Activity] = Field(None, description="Afternoon activity, typically 2:00-5:00 PM")
    evening: Optional[MealSlot] = Field(None, description="Evening slot — dinner or evening activity, typically 6:30-9:00 PM")


# ======================== Departure & Return Day Models ========================

class DepartureDay(BaseModel):
    """Details for the departure travel day (Day 0 of the journey)."""
    date: str = Field(..., description="Calendar date string, e.g., 'Saturday, October 5'")
    home_to_airport_time: str = Field(..., description="Time to leave home for airport, e.g., '7:00 AM'")
    flight_departure: str = Field(..., description="Flight departure details, e.g., '10:00 AM from LAX Terminal 5'")
    flight_arrival: str = Field(..., description="Flight arrival details, e.g., '6:00 PM at NRT Terminal 2'")
    flight_duration: str = Field(default="", description="Total flight time, e.g., '14h 30m'")
    hotel_check_in: str = Field(..., description="Hotel check-in time, e.g., '8:00 PM at The Grand Hotel'")
    first_dinner: Optional[Restaurant] = Field(None, description="First dinner recommendation near hotel")
    notes: str = Field(default="", description="Extra tips for the departure day")


class ReturnDay(BaseModel):
    """Details for the return travel day (final day of the journey)."""
    date: str = Field(..., description="Calendar date string, e.g., 'Friday, October 11'")
    hotel_checkout: str = Field(..., description="Hotel checkout time, e.g., '11:00 AM'")
    last_breakfast: Optional[Restaurant] = Field(None, description="Final breakfast near hotel before checkout")
    airport_transfer: str = Field(..., description="Transfer to airport, e.g., 'Taxi/shuttle at 12:00 PM, ~40 min'")
    flight_departure: str = Field(..., description="Return flight departure, e.g., '3:00 PM from NRT'")
    flight_arrival: str = Field(..., description="Arrival home, e.g., '10:00 AM LAX next day'")
    flight_duration: str = Field(default="", description="Total flight time")
    notes: str = Field(default="", description="Extra tips for the return day")


# ======================== Budget Summary ========================

class TripBudgetSummary(BaseModel):
    """Estimated cost breakdown for the entire trip."""
    accommodation_total: int = Field(..., ge=0, description="Total accommodation cost (nights × price_per_night)")
    activity_cost_estimate: int = Field(..., ge=0, description="Estimated total for all activities")
    transport_cost_estimate: int = Field(..., ge=0, description="Transport cost (flights or driving)")
    meals_cost_estimate: int = Field(default=0, ge=0, description="Estimated total meals budget")
    grand_total_min: int = Field(..., ge=0, description="Conservative total estimate")
    grand_total_max: int = Field(..., ge=0, description="High-end total estimate")
    currency: str = Field(default="USD", description="Currency code")
    notes: str = Field(default="", description="Budget notes or caveats")


# ======================== Day Itinerary ========================

class DayType(str, Enum):
    departure = "departure"
    full_day = "full_day"
    return_ = "return"  # trailing underscore avoids Python keyword conflict; value is "return"


class DayItinerary(BaseModel):
    """Complete itinerary for a single full activity day."""
    day_number: int = Field(..., ge=1, le=9, description="Day number (1-based, for full activity days only)")
    date: Optional[str] = Field(None, description="Calendar date, e.g., 'Sunday, October 6'")
    theme: str = Field(..., description="Day theme, e.g., 'Cultural Immersion'")
    day_type: DayType = Field(default=DayType.full_day, description="Type of day")

    # New 5-slot schedule (preferred)
    schedule: Optional[FullDaySchedule] = Field(None, description="5-slot daily schedule (breakfast → morning → lunch → afternoon → dinner)")

    # Legacy 3-slot fields — kept for backward compatibility; set to None in new itineraries
    morning: Optional[TimeSlot] = Field(None, description="(Legacy) morning slot")
    afternoon: Optional[TimeSlot] = Field(None, description="(Legacy) afternoon slot")
    evening: Optional[TimeSlot] = Field(None, description="(Legacy) evening slot")


# ======================== Complete Itinerary ========================

class TripMetadata(BaseModel):
    """Trip overview information."""
    destination: str = Field(..., description="Primary destination")
    origin: str = Field(..., description="Starting location")
    departure_date: str = Field(..., description="Departure date (YYYY-MM-DD or readable)")
    return_date: str = Field(..., description="Return date (YYYY-MM-DD or readable)")
    duration_days: int = Field(..., ge=1, le=9, description="Trip duration in activity days (excluding travel days)")
    purpose: str = Field(..., description="Trip purpose")
    travel_pack: Literal["solo", "couple", "family", "friends", "other"] = Field(
        ..., description="Travel party type"
    )


class StructuredItinerary(BaseModel):
    """
    Complete structured itinerary with all components.
    This is the canonical representation that gets registered in component_registry.
    """
    metadata: TripMetadata = Field(..., description="Trip overview")

    accommodation_options: List[AccommodationOption] = Field(
        ...,
        min_length=3,
        max_length=3,
        description="Exactly 3 hotel options for user to choose from"
    )

    transport_options: List[TransportOption] = Field(
        ...,
        min_length=1,
        max_length=3,
        description="1-3 transport options (recommended option should be first)"
    )

    # Travel days (departure + return)
    departure_day: Optional[DepartureDay] = Field(
        None, description="Departure travel day details (home → airport → hotel)"
    )
    return_day: Optional[ReturnDay] = Field(
        None, description="Return travel day details (hotel → airport → home)"
    )

    # Full activity days
    days: List[DayItinerary] = Field(
        default_factory=list,
        max_length=9,
        description="Full activity days (empty until hotel selected)"
    )

    # Budget summary
    budget_summary: Optional[TripBudgetSummary] = Field(
        None, description="Estimated trip cost breakdown"
    )

    pro_tips: List[str] = Field(
        default_factory=list,
        description="General trip tips (5-10 items)"
    )

    @field_validator('days')
    @classmethod
    def validate_days_sequential(cls, v: List[DayItinerary]) -> List[DayItinerary]:
        if not v:
            return v
        sorted_days = sorted(v, key=lambda d: d.day_number)
        for i, day in enumerate(sorted_days, start=1):
            if day.day_number != i:
                day.day_number = i
        return sorted_days

    @field_validator('pro_tips')
    @classmethod
    def validate_tips(cls, v: List[str]) -> List[str]:
        return v[:10]


# ======================== Helper Functions ========================

def validate_itinerary(data: dict) -> StructuredItinerary:
    return StructuredItinerary.model_validate(data)


def itinerary_to_dict(itinerary) -> dict:
    if isinstance(itinerary, BaseModel):
        return itinerary.model_dump()
    return dict(itinerary)


def dict_to_itinerary(data: dict) -> StructuredItinerary:
    return StructuredItinerary.model_validate(data)
