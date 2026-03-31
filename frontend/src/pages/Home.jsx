import React, { useState, useEffect, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { 
  LogOut, 
  Send, 
  Plane, 
  MapPin, 
  Sparkles,
  Loader2,
  Coffee,
  Sun,
  Moon,
  Utensils,
  Clock,
  DollarSign,
  ChevronDown,
  ChevronUp,
  Lightbulb
} from 'lucide-react';
import { sendChatMessage } from '../services/travelService';

function detectHotelSelection(text) {
  if (!text) return false;
  const lower = text.toLowerCase();
  return (
    (lower.includes('hotel 1') || lower.includes('option 1') || lower.includes('**1.') || lower.includes('option 1:')) &&
    (lower.includes('hotel 2') || lower.includes('option 2') || lower.includes('**2.') || lower.includes('option 2:')) &&
    (lower.includes('which hotel') || lower.includes('which option') || lower.includes('(1, 2, or 3)') || lower.includes('choose a hotel'))
  );
}

function extractConflictOptions(text) {
  if (!text) return [];
  if (!text.toLowerCase().includes('conflict') && !text.toLowerCase().includes('option')) return [];
  const options = [];
  const patterns = [
    /[Oo]ption\s+[A-C][):]\s*(.+?)(?=\n|[Oo]ption\s+[A-C]|$)/gs,
    /^[A-C][):]\s*(.+?)$/gm,
  ];
  for (const pattern of patterns) {
    const matches = [...text.matchAll(pattern)];
    if (matches.length >= 2) {
      for (const match of matches) {
        const opt = match[1].trim().replace(/\*\*/g, '').slice(0, 100);
        if (opt && !options.includes(opt)) options.push(opt);
      }
      break;
    }
  }
  return options.slice(0, 3);
}

// ——— Itinerary sub-components ———

function TravelDayCard({ day, type }) {
  const [open, setOpen] = useState(true);
  if (!day) return null;
  const isReturn = type === 'return';

  return (
    <div className="rounded-2xl border border-blue-200 bg-blue-50 overflow-hidden mb-3">
      <button
        onClick={() => setOpen(o => !o)}
        className="w-full flex items-center gap-2 px-4 py-3 text-left"
      >
        <div className="w-7 h-7 rounded-full bg-blue-500 flex items-center justify-center flex-shrink-0">
          <Plane className={`w-3.5 h-3.5 text-white ${isReturn ? 'rotate-180' : ''}`} />
        </div>
        <div className="flex-1 min-w-0">
          <p className="text-xs font-bold text-blue-700 uppercase tracking-wide">
            {isReturn ? 'Return Day' : 'Departure Day'}
          </p>
          <p className="text-sm font-semibold text-gray-800 truncate">{day.date}</p>
        </div>
        {open ? <ChevronUp className="w-4 h-4 text-gray-400" /> : <ChevronDown className="w-4 h-4 text-gray-400" />}
      </button>

      {open && (
        <div className="px-4 pb-4 space-y-2 text-sm">
          {!isReturn ? (
            <>
              <FlightRow icon="🏠" label="Leave home" value={day.home_to_airport_time} />
              <FlightRow icon="🛫" label="Depart" value={day.flight_departure} />
              <FlightRow icon="🛬" label="Arrive" value={day.flight_arrival} />
              {day.flight_duration && <FlightRow icon="⏱" label="Flight time" value={day.flight_duration} />}
              <FlightRow icon="🏨" label="Check-in" value={day.hotel_check_in} />
              {day.first_dinner && (
                <div className="mt-2 p-2 bg-white rounded-xl border border-blue-100">
                  <p className="text-xs font-semibold text-gray-600 mb-1">🍽️ First Dinner</p>
                  <p className="text-xs font-medium text-gray-800">{day.first_dinner.name} · {day.first_dinner.time}</p>
                  <p className="text-xs text-gray-500">{day.first_dinner.cuisine} · {day.first_dinner.price_range} · {day.first_dinner.description}</p>
                </div>
              )}
              {day.notes && <p className="text-xs text-blue-600 italic mt-1">{day.notes}</p>}
            </>
          ) : (
            <>
              {day.last_breakfast && (
                <div className="mb-2 p-2 bg-white rounded-xl border border-blue-100">
                  <p className="text-xs font-semibold text-gray-600 mb-1">🥐 Last Breakfast</p>
                  <p className="text-xs font-medium text-gray-800">{day.last_breakfast.name}</p>
                  <p className="text-xs text-gray-500">{day.last_breakfast.cuisine} · {day.last_breakfast.price_range}</p>
                </div>
              )}
              <FlightRow icon="🏨" label="Checkout" value={day.hotel_checkout} />
              <FlightRow icon="🚕" label="To airport" value={day.airport_transfer} />
              <FlightRow icon="🛫" label="Depart" value={day.flight_departure} />
              <FlightRow icon="🛬" label="Arrive home" value={day.flight_arrival} />
              {day.flight_duration && <FlightRow icon="⏱" label="Flight time" value={day.flight_duration} />}
              {day.notes && <p className="text-xs text-blue-600 italic mt-1">{day.notes}</p>}
            </>
          )}
        </div>
      )}
    </div>
  );
}

function FlightRow({ icon, label, value }) {
  return (
    <div className="flex items-start gap-2">
      <span className="text-sm">{icon}</span>
      <div>
        <span className="text-xs text-gray-500">{label}: </span>
        <span className="text-xs font-medium text-gray-800">{value}</span>
      </div>
    </div>
  );
}

function DayCard({ day, index }) {
  const [open, setOpen] = useState(index === 0);
  const sched = day.schedule;

  // MealSlot unwrap: breakfast/lunch/evening are {restaurant?, activity?} objects
  const _unwrapMealSlot = (slotLabel, icon, color, mealSlot) => {
    if (!mealSlot) return null;
    const item = mealSlot.restaurant || mealSlot.activity;
    if (!item) return null;
    const kind = mealSlot.restaurant ? 'restaurant' : 'activity';
    return { icon, label: slotLabel, color, item, kind };
  };

  const slots = sched ? [
    _unwrapMealSlot('Breakfast', <Coffee className="w-3 h-3" />, 'text-amber-600', sched.breakfast),
    sched.morning_activity && { icon: <Sun className="w-3 h-3" />, label: 'Morning', color: 'text-orange-500', item: sched.morning_activity, kind: 'activity' },
    _unwrapMealSlot('Lunch', <Utensils className="w-3 h-3" />, 'text-green-600', sched.lunch),
    sched.afternoon_activity && { icon: <Sun className="w-3 h-3" />, label: 'Afternoon', color: 'text-yellow-600', item: sched.afternoon_activity, kind: 'activity' },
    _unwrapMealSlot('Evening', <Moon className="w-3 h-3" />, 'text-purple-600', sched.evening),
  ].filter(Boolean) : [];

  const legacySlots = !sched && day.morning ? [
    day.morning?.activity   && { icon: <Sun className="w-3 h-3" />,    label: 'Morning',   color: 'text-orange-500', item: day.morning.activity,   kind: 'activity' },
    day.morning?.restaurant && { icon: <Coffee className="w-3 h-3" />, label: 'Morning',   color: 'text-amber-600',  item: day.morning.restaurant, kind: 'restaurant' },
    day.afternoon?.activity   && { icon: <Sun className="w-3 h-3" />,  label: 'Afternoon', color: 'text-yellow-600', item: day.afternoon.activity, kind: 'activity' },
    day.afternoon?.restaurant && { icon: <Utensils className="w-3 h-3" />, label: 'Lunch', color: 'text-green-600',  item: day.afternoon.restaurant, kind: 'restaurant' },
    day.evening?.activity   && { icon: <Moon className="w-3 h-3" />,   label: 'Evening',   color: 'text-indigo-600', item: day.evening.activity,  kind: 'activity' },
    day.evening?.restaurant && { icon: <Utensils className="w-3 h-3" />, label: 'Dinner',  color: 'text-purple-600', item: day.evening.restaurant, kind: 'restaurant' },
  ].filter(Boolean) : [];

  const displaySlots = slots.length > 0 ? slots : legacySlots;

  return (
    <div className="rounded-2xl border border-gray-200 bg-white overflow-hidden mb-3">
      <button
        onClick={() => setOpen(o => !o)}
        className="w-full flex items-center gap-2 px-4 py-3 text-left hover:bg-gray-50 transition-colors"
      >
        <div className="w-7 h-7 rounded-full bg-indigo-100 flex items-center justify-center flex-shrink-0">
          <span className="text-xs font-bold text-indigo-700">{day.day_number}</span>
        </div>
        <div className="flex-1 min-w-0">
          {day.date && <p className="text-xs text-indigo-500 font-medium">{day.date}</p>}
          <p className="text-sm font-semibold text-gray-800 truncate">{day.theme}</p>
        </div>
        {open ? <ChevronUp className="w-4 h-4 text-gray-400" /> : <ChevronDown className="w-4 h-4 text-gray-400" />}
      </button>

      {open && displaySlots.length > 0 && (
        <div className="px-4 pb-3 space-y-2">
          {displaySlots.map((slot, i) => (
            <SlotRow key={i} slot={slot} />
          ))}
        </div>
      )}
    </div>
  );
}

function SlotRow({ slot }) {
  const { icon, label, color, item, kind } = slot;
  const time = kind === 'activity' ? item.time_start : item.time;
  const name = item.name;
  const detail = kind === 'activity'
    ? `${item.duration_minutes}min${item.cost_adult ? ` · $${Math.round(item.cost_adult)}/adult` : ''}`
    : `${item.cuisine} · ${item.price_range}`;
  const desc = item.description;

  return (
    <div className="flex gap-2 p-2 rounded-xl bg-gray-50">
      <div className={`mt-0.5 flex-shrink-0 ${color}`}>{icon}</div>
      <div className="min-w-0">
        <div className="flex items-center gap-1.5 flex-wrap">
          <span className="text-xs font-semibold text-gray-700">{name}</span>
          {time && (
            <span className="text-xs text-gray-400 flex items-center gap-0.5">
              <Clock className="w-2.5 h-2.5" />{time}
            </span>
          )}
          <span className="text-xs text-gray-400">{detail}</span>
        </div>
        <p className="text-xs text-gray-500 mt-0.5 line-clamp-2">{desc}</p>
      </div>
    </div>
  );
}

function BudgetCard({ budget, nights }) {
  if (!budget) return null;
  return (
    <div className="rounded-2xl border border-green-200 bg-green-50 p-4 mb-3">
      <div className="flex items-center gap-2 mb-3">
        <DollarSign className="w-4 h-4 text-green-600" />
        <p className="text-sm font-bold text-green-800">Estimated Budget</p>
      </div>
      <div className="space-y-1.5 text-xs">
        {nights > 0 && (
          <BudgetRow label={`🏨 Accommodation (${nights} nights)`} value={`$${budget.accommodation_total}`} />
        )}
        <BudgetRow label="🎭 Activities" value={`$${budget.activity_cost_estimate}`} />
        <BudgetRow label="✈️ Transport" value={`$${budget.transport_cost_estimate}`} />
        {budget.meals_cost_estimate > 0 && (
          <BudgetRow label="🍽️ Meals" value={`$${budget.meals_cost_estimate}`} />
        )}
        <div className="border-t border-green-200 mt-2 pt-2">
          <BudgetRow label="💵 Total estimate" value={`$${budget.grand_total_min}–$${budget.grand_total_max}`} bold />
        </div>
        {budget.notes && <p className="text-gray-500 italic mt-1">{budget.notes}</p>}
      </div>
    </div>
  );
}

function BudgetRow({ label, value, bold }) {
  return (
    <div className={`flex justify-between ${bold ? 'font-bold text-green-800' : 'text-gray-700'}`}>
      <span>{label}</span>
      <span>{value}</span>
    </div>
  );
}

function ProTipsCard({ tips }) {
  const [open, setOpen] = useState(false);
  if (!tips || tips.length === 0) return null;
  return (
    <div className="rounded-2xl border border-amber-200 bg-amber-50 overflow-hidden mb-3">
      <button
        onClick={() => setOpen(o => !o)}
        className="w-full flex items-center gap-2 px-4 py-3 text-left"
      >
        <Lightbulb className="w-4 h-4 text-amber-600 flex-shrink-0" />
        <span className="text-sm font-bold text-amber-800 flex-1">Pro Tips ({tips.length})</span>
        {open ? <ChevronUp className="w-4 h-4 text-amber-400" /> : <ChevronDown className="w-4 h-4 text-amber-400" />}
      </button>
      {open && (
        <div className="px-4 pb-3 space-y-1.5">
          {tips.map((tip, i) => (
            <p key={i} className="text-xs text-amber-900">• {tip}</p>
          ))}
        </div>
      )}
    </div>
  );
}

function ItineraryDisplay({ itinerary }) {
  if (!itinerary) return null;

  const structured = itinerary.structured || {};
  const meta = structured.metadata || {};
  const days = structured.days || [];
  const departureDay = structured.departure_day || null;
  const returnDay = structured.return_day || null;
  const budgetSummary = structured.budget_summary || null;
  const proTips = structured.pro_tips || [];
  const hotels = structured.accommodation_options || [];
  const selectedHotel = hotels[0] || null;

  const hasFullItinerary = days.length > 0;
  const nights = meta.duration_days || days.length || 0;

  return (
    <div className="space-y-1" data-testid="itinerary-display">
      {/* Destination header */}
      <div className="bg-gradient-to-r from-blue-50 to-indigo-50 rounded-2xl p-4 border border-blue-100 mb-3">
        <div className="flex items-start gap-3">
          <MapPin className="w-5 h-5 text-blue-600 mt-0.5 flex-shrink-0" />
          <div className="min-w-0">
            <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide">Destination</p>
            <p className="text-lg font-bold text-blue-700 truncate">
              {meta.destination || itinerary.destination || 'Your Trip'}
            </p>
            {meta.departure_date && (
              <p className="text-xs text-gray-500 mt-0.5">
                {meta.departure_date} → {meta.return_date} · {nights} days
              </p>
            )}
            {selectedHotel && (
              <p className="text-xs text-indigo-600 mt-1 font-medium">
                🏨 {selectedHotel.name} · ${selectedHotel.price_per_night}/night
              </p>
            )}
          </div>
        </div>
      </div>

      {hasFullItinerary ? (
        <>
          <TravelDayCard day={departureDay} type="departure" />
          {days.map((day, i) => (
            <DayCard key={day.day_number} day={day} index={i} />
          ))}
          <TravelDayCard day={returnDay} type="return" />
          <BudgetCard budget={budgetSummary} nights={nights} />
          <ProTipsCard tips={proTips} />
        </>
      ) : (
        <div className="text-center py-4">
          <p className="text-sm text-gray-500">Choose a hotel to unlock the full itinerary</p>
          {hotels.length > 0 && (
            <div className="mt-3 space-y-2">
              {hotels.map((hotel, i) => (
                <div key={i} className="text-left p-3 bg-gray-50 rounded-xl border border-gray-200 text-xs">
                  <p className="font-semibold text-gray-800">{i + 1}. {hotel.name}</p>
                  <p className="text-gray-500">{hotel.location} · ${hotel.price_per_night}/night</p>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ——— Main component ———

const Home = ({ onLogout }) => {
  const [messages, setMessages] = useState([]);
  const [inputMessage, setInputMessage] = useState('');
  const [conversationId, setConversationId] = useState(null);
  const [itinerary, setItinerary] = useState(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState(null);
  const messagesEndRef = useRef(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages]);

  useEffect(() => {
    const savedConvId = localStorage.getItem('conversationId');
    if (savedConvId) setConversationId(savedConvId);
    setMessages([{
      role: 'assistant',
      content: "Hello! I'm your AI travel assistant. Tell me where you'd like to go, when, and what you're interested in, and I'll help you plan the perfect trip!",
      timestamp: new Date(),
    }]);
  }, []);

  const sendMessage = async (text) => {
    if (!text.trim() || isLoading) return;
    const userMessage = { role: 'user', content: text, timestamp: new Date() };
    setMessages(prev => [...prev, userMessage]);
    setInputMessage('');
    setIsLoading(true);
    setError(null);
    try {
      const response = await sendChatMessage(text, conversationId);
      if (response.conversation_id) {
        setConversationId(response.conversation_id);
        localStorage.setItem('conversationId', response.conversation_id);
      }
      setMessages(prev => [...prev, { role: 'assistant', content: response.message, timestamp: new Date() }]);
      if (response.itinerary) setItinerary(response.itinerary);
    } catch (err) {
      console.error('Error sending message:', err);
      setError('Failed to send message. Please try again.');
      setMessages(prev => [...prev, { role: 'assistant', content: "I'm sorry, I encountered an error. Please try again.", timestamp: new Date() }]);
    } finally {
      setIsLoading(false);
    }
  };

  const handleSendMessage = async (e) => { e.preventDefault(); await sendMessage(inputMessage); };
  const handleQuickReply = async (text) => { await sendMessage(text); };

  const lastAiMessage = [...messages].reverse().find(m => m.role === 'assistant');
  const lastAiContent = lastAiMessage?.content || '';
  const showHotelButtons = !isLoading && detectHotelSelection(lastAiContent);
  const conflictOptions = !isLoading ? extractConflictOptions(lastAiContent) : [];
  const showConflictOptions = conflictOptions.length >= 2;

  return (
    <div className="min-h-screen bg-gradient-to-br from-blue-50 via-indigo-50 to-purple-50">
      <header className="bg-white/80 backdrop-blur-xl border-b border-gray-200 sticky top-0 z-50" data-testid="header">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-4">
          <div className="flex items-center justify-between">
            <motion.div initial={{ opacity: 0, x: -20 }} animate={{ opacity: 1, x: 0 }} className="flex items-center gap-3">
              <div className="w-10 h-10 bg-gradient-to-br from-blue-500 to-indigo-600 rounded-xl flex items-center justify-center">
                <Plane className="w-6 h-6 text-white" />
              </div>
              <div>
                <h1 className="text-xl font-bold text-gray-800">Trip Planner</h1>
                <p className="text-xs text-gray-600">AI Travel Assistant</p>
              </div>
            </motion.div>
            <motion.button
              initial={{ opacity: 0, x: 20 }} animate={{ opacity: 1, x: 0 }}
              whileHover={{ scale: 1.05 }} whileTap={{ scale: 0.95 }}
              onClick={onLogout}
              className="flex items-center gap-2 px-4 py-2 bg-red-50 text-red-600 rounded-xl hover:bg-red-100 transition-colors duration-200"
              data-testid="logout-button"
            >
              <LogOut className="w-4 h-4" />
              <span className="font-medium">Logout</span>
            </motion.button>
          </div>
        </div>
      </header>

      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          {/* Chat panel */}
          <div className="lg:col-span-2">
            <motion.div
              initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }}
              className="bg-white/80 backdrop-blur-xl rounded-3xl shadow-xl border border-white/20 overflow-hidden"
              style={{ height: 'calc(100vh - 200px)' }}
            >
              <div className="flex flex-col h-full">
                <div className="flex-1 overflow-y-auto p-6 space-y-4 custom-scrollbar" data-testid="chat-messages">
                  <AnimatePresence mode="popLayout">
                    {messages.map((message, index) => (
                      <motion.div
                        key={index}
                        initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}
                        exit={{ opacity: 0, y: -10 }} transition={{ duration: 0.3 }}
                        className={`flex ${message.role === 'user' ? 'justify-end' : 'justify-start'}`}
                      >
                        <div
                          className={`max-w-[80%] rounded-2xl px-4 py-3 ${
                            message.role === 'user'
                              ? 'bg-gradient-to-r from-blue-500 to-indigo-600 text-white'
                              : 'bg-gray-100 text-gray-800'
                          }`}
                          data-testid={`message-${message.role}`}
                        >
                          <p className="text-sm whitespace-pre-wrap">{message.content}</p>
                        </div>
                      </motion.div>
                    ))}
                  </AnimatePresence>

                  {isLoading && (
                    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="flex justify-start">
                      <div className="bg-gray-100 rounded-2xl px-4 py-3 flex items-center gap-2">
                        <Loader2 className="w-4 h-4 animate-spin text-indigo-600" />
                        <span className="text-sm text-gray-600">AI is thinking...</span>
                      </div>
                    </motion.div>
                  )}

                  {/* Hotel selection quick-reply buttons */}
                  {showHotelButtons && (
                    <motion.div
                      initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}
                      className="flex gap-2 flex-wrap" data-testid="hotel-selection-buttons"
                    >
                      {[1, 2, 3].map(num => (
                        <button
                          key={num}
                          onClick={() => handleQuickReply(`I'll go with option ${num}`)}
                          className="px-4 py-2 bg-indigo-100 text-indigo-700 rounded-xl text-sm font-medium hover:bg-indigo-200 transition-colors border border-indigo-200"
                          data-testid={`hotel-option-${num}`}
                        >
                          Hotel {num}
                        </button>
                      ))}
                    </motion.div>
                  )}

                  {/* Conflict resolution option buttons */}
                  {showConflictOptions && (
                    <motion.div
                      initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}
                      className="flex flex-col gap-2" data-testid="conflict-options"
                    >
                      <p className="text-xs text-gray-500 font-medium">Choose a resolution:</p>
                      {conflictOptions.map((opt, i) => (
                        <button
                          key={i}
                          onClick={() => handleQuickReply(opt)}
                          className="text-left px-4 py-2 bg-amber-50 text-amber-800 rounded-xl text-sm hover:bg-amber-100 transition-colors border border-amber-200"
                          data-testid={`conflict-option-${i}`}
                        >
                          {String.fromCharCode(65 + i)}) {opt}
                        </button>
                      ))}
                    </motion.div>
                  )}

                  <div ref={messagesEndRef} />
                </div>

                {error && (
                  <div className="px-6 py-2">
                    <div className="bg-red-50 border border-red-200 text-red-700 px-4 py-2 rounded-xl text-sm" data-testid="error-display">
                      {error}
                    </div>
                  </div>
                )}

                <form onSubmit={handleSendMessage} className="p-6 border-t border-gray-200">
                  <div className="flex gap-3">
                    <input
                      type="text"
                      value={inputMessage}
                      onChange={e => setInputMessage(e.target.value)}
                      placeholder="Where would you like to go? Tell me about your dream trip..."
                      className="flex-1 px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-indigo-500 focus:border-transparent transition-all duration-200 bg-white/50 backdrop-blur-sm"
                      disabled={isLoading}
                      data-testid="message-input"
                    />
                    <motion.button
                      type="submit"
                      disabled={isLoading || !inputMessage.trim()}
                      whileHover={{ scale: 1.05 }} whileTap={{ scale: 0.95 }}
                      className="px-6 py-3 bg-gradient-to-r from-blue-500 to-indigo-600 text-white rounded-xl font-medium shadow-lg hover:shadow-xl transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed disabled:transform-none"
                      data-testid="send-button"
                    >
                      <Send className="w-5 h-5" />
                    </motion.button>
                  </div>
                </form>
              </div>
            </motion.div>
          </div>

          {/* Itinerary panel */}
          <div className="lg:col-span-1">
            <motion.div
              initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.2 }}
              className="bg-white/80 backdrop-blur-xl rounded-3xl shadow-xl border border-white/20 p-6"
              style={{ height: 'calc(100vh - 200px)' }}
            >
              <div className="flex items-center gap-2 mb-4">
                <Sparkles className="w-6 h-6 text-indigo-600" />
                <h2 className="text-xl font-bold text-gray-800">Your Itinerary</h2>
              </div>

              <div className="overflow-y-auto custom-scrollbar" style={{ height: 'calc(100% - 56px)' }}>
                {itinerary ? (
                  <ItineraryDisplay itinerary={itinerary} />
                ) : (
                  <div className="flex flex-col items-center justify-center h-full text-center" data-testid="no-itinerary">
                    <div className="w-20 h-20 bg-gradient-to-br from-blue-100 to-indigo-100 rounded-full flex items-center justify-center mb-4">
                      <MapPin className="w-10 h-10 text-indigo-600" />
                    </div>
                    <p className="text-gray-600 mb-2">No itinerary yet</p>
                    <p className="text-sm text-gray-500">Start chatting to plan your perfect trip!</p>
                  </div>
                )}
              </div>
            </motion.div>
          </div>
        </div>
      </div>
    </div>
  );
};

export default Home;
