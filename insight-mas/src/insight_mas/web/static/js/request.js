export function initialRequestState() {
  return {
    status: "idle",
    requestId: 0,
    question: "",
    response: null,
    error: null,
  };
}

export function reduceRequestState(current, action) {
  const state = current || initialRequestState();
  switch (action.type) {
    case "start":
      return {
        status: "loading",
        requestId: action.requestId,
        question: action.question,
        response: null,
        error: null,
      };
    case "success":
      if (state.requestId !== action.requestId || state.status !== "loading") {
        return state;
      }
      return {
        ...state,
        status: "success",
        response: action.response ?? null,
        error: null,
      };
    case "error":
      if (state.requestId !== action.requestId || state.status !== "loading") {
        return state;
      }
      return {
        ...state,
        status: "error",
        error: action.error ?? null,
      };
    case "abort":
      if (state.requestId !== action.requestId || state.status !== "loading") {
        return state;
      }
      return {
        ...state,
        status: "aborted",
      };
    case "reset":
      return initialRequestState();
    default:
      return state;
  }
}

