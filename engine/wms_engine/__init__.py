"""Warehouse decision models. Plain Python in, plain Python out: no web or database code lives here.

    layout       the building as walking distances
    routing      the order in which a picker visits the stops of one trip
    standards    how long each kind of work should take
    allocation   which stock fills which order line
    cartonize    which boxes an order is packed in
    batching     which orders share a pick trip
    schedule     who does which task, and when
    putaway      where a received pallet goes
    slotting     which product sits in which pick location
    labor        how many people each kind of work needs, hour by hour
    dock         which truck goes to which door
    stock        reorder points, stock health and cycle counts
"""
