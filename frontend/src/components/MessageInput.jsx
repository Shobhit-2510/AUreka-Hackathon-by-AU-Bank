import React, {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
} from 'react';
import { Loader2, Mic, MicOff, Paperclip, Send } from 'lucide-react';

function mergeDictatedText(prefix, transcript) {
  const spoken = String(transcript || '');
  if (!spoken) return prefix;
  if (!prefix || !prefix.trim()) return spoken;
  if (/\s$/.test(prefix) || /^\s/.test(spoken)) {
    return `${prefix}${spoken}`;
  }
  return `${prefix} ${spoken}`;
}

function hasTransferFiles(dataTransfer) {
  if (!dataTransfer) return false;
  if (dataTransfer.files && dataTransfer.files.length > 0) return true;
  const items = Array.from(dataTransfer.items || []);
  if (items.some((item) => item?.kind === 'file')) return true;
  const types = Array.from(dataTransfer.types || []);
  return types.includes('Files');
}

/**
 * Bottom-fixed Message Input Composer.
 * Supports Enter to send, Shift+Enter for newline, ordinary Web Speech API dictation
 * via the microphone button, and loading state. Document uploads remain disabled while
 * backend document ingestion is unsupported.
 */
const MessageInput = forwardRef(function MessageInput(
  {
    copy,
    language,
    value,
    onChange,
    onSendMessage,
    isLoading,
    onVoiceDictationError,
    placeholder,
  },
  ref
) {
  const isControlled = value !== undefined;
  const [internalText, setInternalText] = useState('');
  const text = isControlled ? value : internalText;

  const [attachmentNotice, setAttachmentNotice] = useState('');
  const [isDictating, setIsDictating] = useState(false);

  const composerRef = useRef(null);
  const textareaRef = useRef(null);
  const micButtonRef = useRef(null);
  const sendButtonRef = useRef(null);
  const recognitionRef = useRef(null);
  const noticeTimerRef = useRef(null);

  const latestTextRef = useRef(text);
  const prevTextRef = useRef(text);
  const submitLockRef = useRef(false);
  const submitSeqRef = useRef(0);
  const dictationPrefixRef = useRef('');
  const dictationFocusedRef = useRef(false);
  const pendingCaretEndRef = useRef(false);
  const lastPointerInsideShellRef = useRef(false);

  useEffect(() => {
    if (prevTextRef.current !== text) {
      prevTextRef.current = text;
      latestTextRef.current = text;
    }
  }, [text]);

  useEffect(() => {
    return () => {
      if (noticeTimerRef.current) {
        clearTimeout(noticeTimerRef.current);
      }
    };
  }, []);

  const attachmentUnavailableMessage =
    copy?.attachmentUnavailable || 'Document uploads are currently unavailable.';

  const notifyAttachmentUnavailable = useCallback(() => {
    if (noticeTimerRef.current) {
      clearTimeout(noticeTimerRef.current);
    }
    setAttachmentNotice(attachmentUnavailableMessage);
    noticeTimerRef.current = setTimeout(() => {
      setAttachmentNotice('');
      noticeTimerRef.current = null;
    }, 4500);
  }, [attachmentUnavailableMessage]);

  const updateText = useCallback(
    (nextText) => {
      latestTextRef.current = nextText;
      if (!isControlled) {
        setInternalText(nextText);
      }
      onChange?.(nextText);
    },
    [isControlled, onChange]
  );

  const focusMessageInput = useCallback((moveCaretToEnd = true) => {
    const el = textareaRef.current;
    if (!el || el.disabled) return;
    if (typeof el.focus === 'function') {
      el.focus();
    }
    if (moveCaretToEnd && typeof el.setSelectionRange === 'function') {
      const len = el.value.length;
      try {
        el.setSelectionRange(len, len);
      } catch {
        // Ignore selection errors in unsupported environments
      }
    }
  }, []);

  const restoreFocusToInputIfNeeded = useCallback(
    ({ allowWhenTextareaFocused = false } = {}) => {
      if (latestTextRef.current.trim().length === 0) return;
      const rootNode = composerRef.current?.getRootNode?.() || document;
      const active =
        'activeElement' in rootNode ? rootNode.activeElement : document.activeElement;
      const isFocusOnMicOrUnfocused =
        !active ||
        active === document.body ||
        active === document.documentElement ||
        active === micButtonRef.current ||
        micButtonRef.current?.contains(active);
      if (
        isFocusOnMicOrUnfocused ||
        (allowWhenTextareaFocused && active === textareaRef.current)
      ) {
        pendingCaretEndRef.current = true;
        focusMessageInput(true);
      }
    },
    [focusMessageInput]
  );

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 110)}px`;
  }, [text]);

  useEffect(() => {
    if (!pendingCaretEndRef.current) return;
    pendingCaretEndRef.current = false;
    const el = textareaRef.current;
    if (!el || el.disabled) return;
    const rootNode = composerRef.current?.getRootNode?.() || document;
    const active =
      'activeElement' in rootNode ? rootNode.activeElement : document.activeElement;
    if (active === el && typeof el.setSelectionRange === 'function') {
      const len = el.value.length;
      try {
        el.setSelectionRange(len, len);
      } catch {
        // Ignore selection errors in unsupported environments
      }
    }
  }, [text]);

  const stopRecognition = useCallback(({ abort = false } = {}) => {
    const recognition = recognitionRef.current;
    if (!recognition) {
      setIsDictating(false);
      return;
    }

    if (abort) {
      // Clear callbacks before aborting on submit/unmount so late results never repopulate a cleared input
      recognition.onresult = null;
      recognition.onerror = null;
      recognition.onend = null;
      recognitionRef.current = null;
      setIsDictating(false);
      try {
        if (typeof recognition.abort === 'function') {
          recognition.abort();
        } else if (typeof recognition.stop === 'function') {
          recognition.stop();
        }
      } catch {
        // Ignore cleanup errors
      }
      return;
    }

    setIsDictating(false);
    try {
      recognition.stop?.();
    } catch {
      // Ignore stop errors
    }
  }, []);

  useEffect(() => {
    if (!isLoading) {
      submitSeqRef.current += 1;
      submitLockRef.current = false;
    }
  }, [isLoading]);

  useEffect(() => {
    return () => {
      stopRecognition({ abort: true });
    };
  }, [stopRecognition]);

  const canSend = text.trim().length > 0 && !isLoading;

  const submitCurrent = useCallback(() => {
    const trimmed = latestTextRef.current.trim();
    if (!trimmed || isLoading || submitLockRef.current) return false;

    const currentSubmitSeq = ++submitSeqRef.current;
    submitLockRef.current = true;
    stopRecognition({ abort: true });

    updateText('');
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
    }

    try {
      const maybePromise = onSendMessage(trimmed);
      Promise.resolve(maybePromise).then(
        () => {
          if (submitSeqRef.current === currentSubmitSeq) {
            submitLockRef.current = false;
          }
        },
        () => {
          if (submitSeqRef.current === currentSubmitSeq) {
            submitLockRef.current = false;
          }
        }
      );
    } catch (error) {
      if (submitSeqRef.current === currentSubmitSeq) {
        submitLockRef.current = false;
      }
      throw error;
    }
    return true;
  }, [isLoading, onSendMessage, stopRecognition, updateText]);

  const submitCurrentRef = useRef(submitCurrent);
  submitCurrentRef.current = submitCurrent;

  const handleTextareaKeyDown = (event) => {
    if (event.key !== 'Enter') return;
    if (event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.nativeEvent?.isComposing || event.isComposing || event.keyCode === 229) {
      return;
    }
    event.preventDefault();
    submitCurrent();
  };

  useEffect(() => {
    const composerEl = composerRef.current;
    if (!composerEl) return undefined;

    const rootNode = composerEl.getRootNode?.() || document;
    const shellEl = composerEl.closest('.aura-shell');

    const isInteractiveOutsideComposer = (target) => {
      if (!(target instanceof Element)) return false;

      if (
        micButtonRef.current?.contains(target) ||
        sendButtonRef.current?.contains(target)
      ) {
        return false;
      }

      return Boolean(
        target.closest(
          'a[href], button, input, textarea, select, [contenteditable="true"], [contenteditable=""], [role="button"], [role="link"], [role="option"], [role="menuitem"], [role="listbox"], [role="dialog"]'
        )
      );
    };

    const handleRootKeyDown = (event) => {
      if (event.key !== 'Enter') return;
      if (event.defaultPrevented) return;
      if (event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.isComposing || event.keyCode === 229) return;
      if (event.repeat) return;

      if (isLoading || submitLockRef.current) return;
      if (latestTextRef.current.trim().length === 0) return;

      const target = event.target;
      if (target === textareaRef.current) return;

      if (rootNode.querySelector?.('[role="dialog"], [role="listbox"]')) return;

      const isBodyOrRoot =
        target === document.body ||
        target === document.documentElement ||
        target === rootNode;

      const isInsideShell = shellEl
        ? target instanceof Node && shellEl.contains(target)
        : true;

      if (!isBodyOrRoot && !isInsideShell) return;
      if (isInteractiveOutsideComposer(target)) return;

      event.preventDefault();
      if (submitCurrentRef.current()) {
        focusMessageInput(false);
      }
    };

    const handlePointerDown = (event) => {
      if (!shellEl) {
        lastPointerInsideShellRef.current = true;
        return;
      }
      const path = typeof event.composedPath === 'function' ? event.composedPath() : [];
      lastPointerInsideShellRef.current =
        (event.target instanceof Node && shellEl.contains(event.target)) ||
        path.includes(shellEl);
    };

    rootNode.addEventListener('keydown', handleRootKeyDown);
    document.addEventListener('pointerdown', handlePointerDown, true);

    let handleDocumentBodyKeyDown;
    if (rootNode !== document) {
      handleDocumentBodyKeyDown = (event) => {
        const deepestTarget =
          (typeof event.composedPath === 'function' && event.composedPath()[0]) ||
          event.target;
        const isDocumentBodyTarget =
          event.target === document.body || event.target === document.documentElement;
        const isDirectHostTarget =
          event.target === rootNode.host && deepestTarget === rootNode.host;
        if (!isDocumentBodyTarget && !isDirectHostTarget) {
          return;
        }
        if (!lastPointerInsideShellRef.current) return;
        const shadowActive = rootNode.activeElement;
        const resolvedTarget = isDirectHostTarget
          ? shadowActive && shadowActive !== textareaRef.current
            ? shadowActive
            : rootNode
          : event.target;
        handleRootKeyDown({
          key: event.key,
          defaultPrevented: event.defaultPrevented,
          shiftKey: event.shiftKey,
          ctrlKey: event.ctrlKey,
          metaKey: event.metaKey,
          altKey: event.altKey,
          isComposing: event.isComposing,
          keyCode: event.keyCode,
          repeat: event.repeat,
          target: resolvedTarget,
          preventDefault: () => event.preventDefault(),
        });
      };
      document.addEventListener('keydown', handleDocumentBodyKeyDown);
    }

    return () => {
      rootNode.removeEventListener('keydown', handleRootKeyDown);
      document.removeEventListener('pointerdown', handlePointerDown, true);
      if (handleDocumentBodyKeyDown) {
        document.removeEventListener('keydown', handleDocumentBodyKeyDown);
      }
    };
  }, [focusMessageInput, isLoading]);

  const handleComposerDragOver = (event) => {
    if (!hasTransferFiles(event.dataTransfer)) return;
    event.preventDefault();
    if (event.dataTransfer) {
      event.dataTransfer.dropEffect = 'none';
    }
  };

  const handleComposerDrop = (event) => {
    if (!hasTransferFiles(event.dataTransfer)) return;
    event.preventDefault();
    notifyAttachmentUnavailable();
  };

  const handleComposerPaste = (event) => {
    if (!hasTransferFiles(event.clipboardData)) return;
    event.preventDefault();
    notifyAttachmentUnavailable();
  };

  const startDictation = useCallback(() => {
    lastPointerInsideShellRef.current = true;
    focusMessageInput(true);

    const SpeechRecognition =
      typeof window !== 'undefined' &&
      (window.SpeechRecognition || window.webkitSpeechRecognition);

    if (!SpeechRecognition) {
      onVoiceDictationError?.(
        'Speech-to-text dictation is not supported in this browser. Please type your question.'
      );
      return;
    }

    if (recognitionRef.current) {
      stopRecognition({ abort: true });
    }

    const recognition = new SpeechRecognition();
    recognition.lang = language === 'Hindi' ? 'hi-IN' : 'en-IN';
    recognition.interimResults = true;
    recognition.continuous = false;

    dictationPrefixRef.current = latestTextRef.current;
    dictationFocusedRef.current = false;

    recognition.onresult = (event) => {
      if (recognitionRef.current !== recognition) return;
      let transcript = '';
      const results = event?.results || [];
      for (let i = 0; i < results.length; i += 1) {
        transcript += results[i]?.[0]?.transcript || '';
      }
      const nextText = mergeDictatedText(dictationPrefixRef.current, transcript);
      updateText(nextText);

      if (transcript.trim().length > 0 && !dictationFocusedRef.current) {
        dictationFocusedRef.current = true;
        restoreFocusToInputIfNeeded();
      }
    };

    recognition.onerror = (event) => {
      if (recognitionRef.current !== recognition) return;
      recognitionRef.current = null;
      setIsDictating(false);
      const errorCode = event?.error;
      if (errorCode === 'not-allowed' || errorCode === 'service-not-allowed') {
        onVoiceDictationError?.(
          'Microphone permission is required for voice input. Please allow microphone access in your browser settings or type your question.'
        );
      } else if (errorCode === 'audio-capture') {
        onVoiceDictationError?.(
          'No microphone was detected. Please connect a microphone or type your question.'
        );
      } else if (errorCode === 'network') {
        onVoiceDictationError?.(
          'Voice recognition network error. Please try again or type your question.'
        );
      }
      focusMessageInput(true);
    };

    recognition.onend = () => {
      if (recognitionRef.current !== recognition) return;
      recognitionRef.current = null;
      setIsDictating(false);
      restoreFocusToInputIfNeeded({ allowWhenTextareaFocused: true });
    };

    recognitionRef.current = recognition;
    setIsDictating(true);

    if (typeof navigator !== 'undefined' && navigator.permissions?.query) {
      navigator.permissions
        .query({ name: 'microphone' })
        .then((status) => {
          if (status?.state === 'denied' && recognitionRef.current === recognition) {
            stopRecognition({ abort: true });
            onVoiceDictationError?.(
              'Microphone permission is required for voice input. Please allow microphone access in your browser settings or type your question.'
            );
            focusMessageInput(true);
          }
        })
        .catch(() => {
          // Ignore Permissions API unsupported errors
        });
    }

    try {
      recognition.start();
    } catch {
      if (recognitionRef.current === recognition) {
        recognitionRef.current = null;
        setIsDictating(false);
      }
      onVoiceDictationError?.(
        'Microphone permission is required or unavailable. Please check microphone access or type your question.'
      );
      focusMessageInput(true);
    }
  }, [
    focusMessageInput,
    language,
    onVoiceDictationError,
    restoreFocusToInputIfNeeded,
    stopRecognition,
    updateText,
  ]);

  const toggleDictation = () => {
    lastPointerInsideShellRef.current = true;

    if (isDictating && recognitionRef.current) {
      stopRecognition({ abort: false });
      restoreFocusToInputIfNeeded({ allowWhenTextareaFocused: true });
      return;
    }

    startDictation();
  };

  useImperativeHandle(
    ref,
    () => ({
      focusInput: () => focusMessageInput(true),
      startDictation: () => {
        if (!isLoading) {
          startDictation();
        }
      },
    }),
    [focusMessageInput, isLoading, startDictation]
  );

  return (
    <div
      className="aura-composer"
      ref={composerRef}
      onDragOver={handleComposerDragOver}
      onDrop={handleComposerDrop}
      onPaste={handleComposerPaste}
    >
      {attachmentNotice && (
        <div className="aura-composer__notice" role="status">
          <span>{attachmentNotice}</span>
        </div>
      )}

      <div className="aura-composer__bar">
        <textarea
          ref={textareaRef}
          rows={1}
          className="aura-composer__input"
          value={text}
          onChange={(e) => updateText(e.target.value)}
          onKeyDown={handleTextareaKeyDown}
          placeholder={placeholder || copy.inputPlaceholder}
          aria-label={placeholder || copy.inputPlaceholder}
          disabled={isLoading}
        />

        <div className="aura-composer__actions">
          <span
            className="aura-composer__attach-wrap"
            title={attachmentUnavailableMessage}
            onClick={notifyAttachmentUnavailable}
          >
            <button
              type="button"
              className="aura-composer__icon-btn aura-composer__icon-btn--disabled"
              aria-label={attachmentUnavailableMessage}
              aria-disabled="true"
              title={attachmentUnavailableMessage}
              disabled
            >
              <Paperclip size={18} />
            </button>
          </span>

          <button
            ref={micButtonRef}
            type="button"
            className={`aura-composer__icon-btn ${
              isDictating ? 'aura-composer__icon-btn--recording' : ''
            }`}
            onClick={toggleDictation}
            aria-label={isDictating ? 'Stop voice dictation' : 'Dictate question'}
            title={isDictating ? 'Stop voice dictation' : 'Dictate question'}
            disabled={isLoading}
          >
            {isDictating ? <MicOff size={18} /> : <Mic size={18} />}
          </button>

          <button
            ref={sendButtonRef}
            type="button"
            className="aura-composer__send-btn"
            onClick={submitCurrent}
            disabled={!canSend}
            aria-label="Send message"
            title="Send message"
          >
            {isLoading ? (
              <Loader2 size={17} className="aura-spin" />
            ) : (
              <Send size={17} />
            )}
          </button>
        </div>
      </div>

      <div className="aura-composer__hint">{copy.inputHint}</div>
    </div>
  );
});

export default MessageInput;
