import { useCallback, useState } from "react";

import { ApiError, api } from "../api/client";
import type { ResultRecord } from "../api/types";
import type { ChartEncoding } from "../chart/defaultEncoding";
import { initialEncoding } from "../chart/initialEncoding";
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
  /** "Đã thêm vào «tên trang»" after a successful add. */
  notice: string;
  clearNotice: () => void;
} {
  const dispatch = useAppDispatch();
  const { page, session, activePageId } = useAppSelector((state) => state.app);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const ready = page !== null;
  const added = useCallback((sid: string, rid: string) => hasResult(page, sid, rid), [page]);
  const clearError = useCallback(() => setError(""), []);
  const clearNotice = useCallback(() => setNotice(""), []);
  const add = useCallback(async (record: ResultRecord, encoding?: ChartEncoding) => {
    if (page === null) return;
    setError(""); setNotice("");
    const loaded = record.rows === undefined ? await onResult(record.id) : undefined;
    const source = loaded && "id" in loaded ? loaded : record;
    const selectedEncoding = record.rows === undefined
      ? initialEncoding(source)
      : encoding ?? initialEncoding(source);
    const input = cardFor(session.sid, source, selectedEncoding);
    const next = { ...page, items: [...page.items, { ...input, missing: false, result: source }] };
    dispatch(pageLoaded(next));
    if (!wid) return;
    try {
      const saved = await api.savePageById(wid, activePageId ?? page.id, toInput(next));
      dispatch(pageLoaded(saved));
      setNotice(`Đã thêm vào «${saved.title}»`);
    } catch (caught) {
      dispatch(pageLoaded(page));
      setError(caught instanceof ApiError ? caught.detail : "Không thể lưu trang tổng quan");
    }
  }, [activePageId, dispatch, onResult, page, session.sid, wid]);

  return { ready, added, add, error, clearError, notice, clearNotice };
}
