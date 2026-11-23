// Spike B renderer boundary. prepare() must draw and verify a first frame offscreen.
class Coordinator {
  constructor(adapter, emit = () => {}, clock = Date.now, commandLimit = Infinity) {
    this.adapter = adapter;
    this.emit = emit;
    this.clock = clock;
    this.generation = 0;
    this.visible = true;
    this.stopped = false;
    this.preferences = {reduceMotion: false, expressions: true, gaze: true};
    this.commands = new Map();
    this.commandLimit = commandLimit;
  }

  receipt(intent, status, reason) {
    const result = {command_id: intent.command_id, character_id: intent.character_id,
      presentation_generation: intent.presentation_generation, status, at: this.clock()};
    if (reason) result.reason = reason;
    this.emit(result);
    return result;
  }

  interrupt() {
    for (const entry of this.commands.values()) {
      if (entry.active) {
        entry.active = false;
        this.adapter.stop(entry.channel);
        entry.result = this.receipt(entry.intent, 'interrupted');
      }
    }
  }

  release() {
    this.interrupt();
    if (this.model) this.adapter.dispose(this.model);
    this.model = null;
  }

  async bind(character, outfit) {
    const generation = ++this.generation;
    const intent = {character_id: character, presentation_generation: generation, command_id: 'bind-' + generation};
    this.interrupt();
    if (this.provisional) {
      this.adapter.dispose(this.provisional);
      this.provisional = null;
      if (this.model && this.character===character) this.adapter.show(this.model);
    }
    this.commands.clear();
    if (this.character !== character) {
      this.release();
      this.binding = null;
    }
    this.character = character;
    this.receipt(intent, 'accepted');
    let staged;
    try {
      if (!this.visible) throw Error('hidden');
      if (this.adapter.begin && !await this.adapter.begin(intent, outfit)) return this.receipt(intent, 'stale_generation');
      if (generation !== this.generation) return this.receipt(intent, 'stale_generation');
      staged = await this.adapter.prepare(outfit, intent);
      if (generation !== this.generation) {
        this.adapter.dispose(staged);
        return this.receipt(intent, 'stale_generation');
      }
      this.provisional = staged;
      this.adapter.show(staged);
      this.adapter.preferences?.(this.preferences,this.stopped);
      this.receipt(intent, 'started');
      if (this.adapter.confirm && !await this.adapter.confirm(intent)) {
        this.adapter.dispose(staged);
        if (this.model && generation === this.generation) this.adapter.show(this.model);
        return this.receipt(intent, 'stale_generation');
      }
      if (generation !== this.generation) {
        this.adapter.dispose(staged);
        return this.receipt(intent, 'stale_generation');
      }
      if (this.model) this.adapter.dispose(this.model);
      this.model = staged;
      this.binding = {character_id: character, outfit_id: outfit, presentation_generation: generation};
      this.adapter.preferences?.(this.preferences, this.stopped);
      return this.receipt(intent, 'completed');
    } catch (error) {
      if (staged && this.model && generation === this.generation) this.adapter.show(this.model);
      if (staged && staged !== this.model) this.adapter.dispose(staged);
      return this.receipt(intent, generation === this.generation ? 'failed' : 'stale_generation', 'first_frame');
    } finally {
      if (this.provisional === staged) this.provisional=null;
    }
  }

  suspend() {
    ++this.generation;
    this.visible = false;
    if (this.provisional) this.adapter.dispose(this.provisional);
    this.provisional=null;
    this.adapter.invalidate?.(this.generation);
    this.release();
  }

  resume() {
    if (this.visible) return;
    this.visible = true;
    if (this.binding) return this.bind(this.character, this.binding.outfit_id);
  }

  configure(preferences) {
    this.preferences = {...this.preferences, ...preferences};
    this.interrupt();
    this.adapter.preferences?.(this.preferences, this.stopped);
  }

  stop() {
    this.stopped = true;
    this.interrupt();
    this.adapter.preferences?.(this.preferences, true);
  }

  async present(intent) {
    const receipt = (status, reason) => this.receipt(intent, status, reason);
    if (intent.presentation_generation !== this.generation || this.character !== intent.character_id)
      return receipt('stale_generation');
    if (!['idle','attentive','listening','thinking','speaking','reacting','resting','unavailable'].includes(intent.semantic_state))
      return receipt('unsupported', 'semantic_state');
    const previous = this.commands.get(intent.command_id);
    if (previous) return previous.result;
    if (!this.visible || !this.model || intent.outfit_id !== this.binding?.outfit_id ||
        this.binding.presentation_generation !== this.generation || intent.expires_at <= this.clock())
      return receipt('interrupted', 'inactive_binding');
    if (this.commands.size >= this.commandLimit) {
      const now = this.clock();
      for (const [id, entry] of this.commands) {
        if (!entry.active && entry.intent.expires_at <= now) this.commands.delete(id);
      }
      if (this.commands.size >= this.commandLimit) return receipt('interrupted', 'command_capacity');
    }
    const channel = intent.channel;
    const available = this.adapter.capabilities(this.model);
    if (!available.includes(channel) || !intent.required_capabilities.every(name => available.includes(name)))
      return receipt('unsupported', 'capability');
    if ((channel === 'lip' && !intent.playback_id) || (channel === 'expression' && !this.preferences.expressions) ||
        (channel === 'gaze' && !this.preferences.gaze) ||
        (this.preferences.reduceMotion && ['motion','ambient','gaze'].includes(channel)))
      return receipt('unsupported', 'presentation_preference');
    if (this.stopped && intent.priority !== 'user') return receipt('interrupted', 'user_stop');
    const priority = ['ambient','dialogue','playback','user','safety'];
    if (!priority.includes(intent.priority)) return receipt('unsupported', 'priority');
    for (const prior of this.commands.values()) {
      if (!prior.active || prior.channel !== channel) continue;
      if (priority.indexOf(prior.intent.priority) > priority.indexOf(intent.priority) ||
          intent.interrupt_policy !== 'replace') return receipt('interrupted', 'occupied');
      prior.active = false;
      this.adapter.stop(channel);
      prior.result = this.receipt(prior.intent, 'interrupted');
    }
    if (intent.priority === 'user') {
      this.stopped = false;
      this.adapter.preferences?.(this.preferences, false);
    }
    const entry = {intent, channel, active: true, result: receipt('accepted')};
    this.commands.set(intent.command_id, entry);
    try {
      const result = await this.adapter.play(this.model, intent, () => {
        if (entry.active && this.generation === intent.presentation_generation)
          entry.result = receipt('started');
      });
      if (entry.active && this.generation === intent.presentation_generation)
        entry.result = receipt(result ? 'completed' : 'unsupported');
    } catch {
      if (entry.active) entry.result = receipt('failed', 'renderer');
    }
    entry.active = false;
    return entry.result;
  }

  cancelPlayback(id) {
    for (const entry of this.commands.values()) {
      if (entry.active && entry.channel === 'lip' && entry.intent.playback_id === id) {
        entry.active = false;
        this.adapter.stop('lip');
        entry.result = this.receipt(entry.intent, 'interrupted');
      }
    }
  }
}
if (typeof module !== 'undefined') module.exports = {Coordinator};
