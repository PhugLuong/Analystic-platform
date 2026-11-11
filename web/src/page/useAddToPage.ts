import { useCallback, useState } from "react";

import { ApiError, api } from "../api/client";
import type { ResultRecord } from "../api/types";
import { defaultEncoding, type ChartEncoding } from "../chart/defaultEncoding";
import { useAppDispatch, useAppSelector } from "../store";
import { pageLoaded } from "../store/appSlice";
import { cardFor, hasResult, toInput } from "./pageOps";

export function useAddToPage(
  wid: string,
  onResult: (id: string) => Promise<ResultRecord | undefined> | ResultRecord | void,
): {
  ready: boolean;
  added: (sid: string, rid: string) => boolean;
  add: (record: ResultRecord, encoding?: ChartEncoding) => Promise<void>;
  error: string;
  clearError: () => void;
} {
  const dispatch = useAppDispatch();
  const { page, session } = useAppSelector((state) => state.app);
  const [error, setError] = useState("");
  const ready = page !== null;
  const added = useCallback((sid: string, rid: string) => hasResult(page, sid, rid), [page]);
  const clearError = useCallback(() => setError(""), []);
  const add = useCallback(async (record: ResultRecord, encoding?: ChartEncoding) => {
    if (page === null) return;
    setError("");
    const loaded = record.rows === undefined ? await onResult(record.id) : undefined;
    const source = loaded && "id" in loaded ? loaded : record;
    const selectedEncoding = record.rows === undefined
      ? defaultEncoding(source.columns, source.rows ?? [], source.ordered)
      : encoding ?? defaultEncoding(source.columns, source.rows ?? [], source.ordered);
    const input = cardFor(session.sid, source, selectedEncoding);
    const next = { ...page, items: [...page.items, { ...input, missing: false, result: source }] };
    dispatch(pageLoaded(next));
    if (!wid) return;
    try {
      dispatch(pageLoaded(await api.savePage(wid, toInput(next))));
    } catch (caught) {
      dispatch(pageLoaded(page));
      setError(caught instanceof ApiError ? caught.detail : "Không thể lưu Page View");
    }
  }, [dispatch, onResult, page, session.sid, wid]);

  return { ready, added, add, error, clearError };
}
